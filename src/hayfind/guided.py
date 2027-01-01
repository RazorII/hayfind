"""guided.py: `hayfind setup` typed alone in a terminal. It asks what it needs on five screens (this Mac, apps,
folders, when, the plan), and `hayfind setup --yes` does the same with the defaults and asks nothing.

- **The settings are written once, after the yes on the last screen.** Until then the choices are in a Run, and the
  profile the downloads and the estimate need is a draft in the state folder's staging folder.
- **The download starts on the first screen**, in a program of its own (Fetch), so the screens go on meanwhile. A no or
  Ctrl-C before the last yes takes out what this run can prove it made (made.py), and says what it left and where. The
  cache itself and what was in it stay.
- **On a Mac that's set up** the screens show its settings and Enter keeps them; a change goes through hayfind.plan as
  every other change of the settings does, and nothing is downloaded.
- The steps after the yes are setup.py's own.

For other commands: choose() asks a numbered question, ask_scans() the one about scanned PDFs, screen_folders(run) is
the folder screen on its own, and screens(run) goes through all five.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import contextlib
import io
import json
import os
import re
import shutil
import signal
import sys
import time

from hayfind import config, labels, made, plan, whats_new
from hayfind import setup as S
from hayfind.plan import Stopped
from hayfind.profile_store import NO_ANSWER, Looks, _below, _plainly

EXIT_NONE = 1                                 # hayfind.cli's: nothing was done

CLOUD = "~/Library/Mobile Documents/com~apple~CloudDocs"
USUAL = ("~/Documents", "~/Desktop", "~/Downloads", CLOUD, "~/Notes")
UNTICKED = ("~/Downloads",)
MANY = 50                                     # another folder in the home folder is listed from this many documents on
INSTALLERS = ["*.dmg", "*.pkg"]               # left out in ~/Downloads
ENV_GB = 1.1                                  # the Python packages, as the README has it
MEASURED = ("Apple M1", "Apple M5 Pro")       # docs/benchmarks.md
LONG_S = 3600                                 # from an hour of work on, setup asks what comes first
GRANT_WAIT_S = 240                            # how long setup waits for the index job's answer about its permission
# On disk per piece of text: the text and its word index, and the numbers of one vector (docs/benchmarks.md: 27 MiB and
# 26 MiB for 5,258 pieces with a model of 1,024 numbers, 112 MiB with one of 4,096 and its second copy).
TEXT_BYTES, VECTOR_BYTES = 5400, 5.3

NOTHING_CHANGED = "Nothing changed."
NOTHING_WAS_CHANGED = "Stopped. Nothing was changed."
STOPPED = ("Stopped. No settings were written. Removed what this run had downloaded (%s). Models that were on this Mac "
           "before are still there.")
OWN_FACT = "Nothing leaves this Mac when you index or search."
SET_UP = "hayfind is already set up on this Mac. The screens show your settings. Enter keeps them."
SCANNERS = ("betterleaks", "gitleaks")        # one of them is enough, the first the better (scanner.pick)
NO_SCANNER = "doesn't index anything, because it can't check texts for secrets"
MISSING_TOOLS = {"betterleaks": ("betterleaks", NO_SCANNER), "gitleaks": ("gitleaks", NO_SCANNER),
                 "pdftotext": ("poppler", "can't read PDFs")}
NOT_INSTALLED = "%s isn't installed. Without it, hayfind %s. To add it: brew install %s"
NO_DISK = "The download is %s GB and this disk has %s GB free. Free up space, or choose a smaller model."
NEW_CHIP = ("hayfind hasn't been measured on this chip yet. Setup times the model on this Mac, which takes about a "
            "minute, then shows how long the first index takes.")
DOWNLOADING = "Downloading %s: %s of %s GB."
GO_ON = "The time is measured on this Mac once the download is done. You can go on; the plan shows it."
COUNTING = ("Counting the files in your folders. macOS may ask whether Terminal may open one of them. If you say no, that "
            "folder stays in the list without a count.")
CLOUD_ALONE = ("iCloud Drive by itself doesn't include Desktop and Documents, even if Finder shows them inside it. Tick "
               "them too if you want them searched.")
NEVER_FETCHED = "Files that aren't downloaded from iCloud are counted, never fetched."
ALWAYS_OUT = "Always left out: password stores, browser data, keychains."
OUT_UNLESS = "Left out unless you add them: apps, ~/Library, photo and music libraries."
FOLDER_QUESTION = ("Type numbers to switch them, a path to add a folder, -path to leave one out, or Enter to go on: ")
SWITCH_QUESTION = "Type numbers to switch them, or Enter to go on: "
IN_DOWNLOADS = "In ~/Downloads, installers (*.dmg, *.pkg) are left out, also from the list of names."
BIG = ("When you're away and the Mac is on power (recommended).",
       "At night, 01:00 to 06:00, or in other hours you choose next.",
       "Now. It also runs while you use the Mac, which gets warmer and slower until it's done. It stops on battery, and "
       "when the Mac gets hot or short of memory.")
NEW_QUESTION = "When should new and changed files be added?"
NEW = ("Within 15 minutes, while the Mac is on power (recommended).", "When you're away from the Mac.")
NEW_NIGHT, NEW_NIGHT_ASK = "At night, %s.", "At night, 01:00 to 06:00, or in other hours you choose next."
HOURS = "The night hours, for everything you set to \"at night\". Press Enter to keep a time."
AT_NIGHT = "At night means %s."
CHANGE_LATER = " To change the hours later: hayfind schedule set night=FROM-TO --apply"
RETYPE = "Type a time like 23:00, or press Enter to keep %s: "
CONNECT = ("Found on this Mac: %s. Connect them to hayfind's search? What a connected app reads from hayfind goes to that "
           "app and to the model it uses.")
CONNECT_GETS = " Claude Code fetches hayfind's plug-in from GitHub."
WRITE = "Write these settings and start?"
SCANS_ANSWERS = ("Only into hayfind's index. Your PDFs stay as they are (recommended).",
                 "Into the PDFs, as an invisible text layer, so other apps can search them too. Signed and protected PDFs "
                 "aren't changed.", "Leave scans alone.")
SCANS_NOTE = "hayfind only stores your answer. Nothing happens to your PDFs in this version."
CLAUDE_CODE = "Claude Code: installed the hayfind plugin. It works in sessions you start from now on."
OTHER_APPS = "https://github.com/RazorII/hayfind/blob/main/docs/other-apps.md"
CLAUDE_DESKTOP_OPENED = "Claude Desktop: opened hayfind's extension. Click Install in Claude to finish."
CLAUDE_DESKTOP = "Claude Desktop: add these lines to its settings file, then restart it (step 4 in %s):" % OTHER_APPS
OSAURUS = "Osaurus: run `hayfind mcp connect osaurus --apply` (steps 5 to 8 in %s)" % OTHER_APPS
PROGRAM = "/bin/bash"
WHAT_ELSE = ("Every bash script launchd starts, or an app runs through bash, can then read every file on this Mac, not only "
             "hayfind's job. If that's more than you want, press s and keep your notes in a folder macOS doesn't protect, "
             "such as ~/Notes.")
CHECK_LATER = "`hayfind doctor` checks again whenever you like."
END = "hayfind is set up. The first index starts %s. `hayfind status` shows how far it is."
TRY = "Exact search works as soon as the first files are collected. Try one:\n  hayfind search --exact \"%s\""

THERE = "  %s: on this Mac already"
EXACT_ONLY = "Go on with exact search only (no download)?"
FIRST_QUESTION = ("What should be ready first? Suggested: notes and reminders, then files and chats, newest first, then "
                  "web pages.")
FIRST_ANSWER = "Enter keeps this. Or type what matters most, such as ~/Work or chats: "
FIRST_WRONG = "That can't be used: it %s."
TIMING = "Timing the model on this Mac..."
PACKAGES = "Installing the Python packages that run the model."
FAILED = "The download didn't work: %s"
NUMBER_PLEASE = "Type a number from 1 to %d, or press Enter: "
YES_PLEASE = "Type y or n: "
NO_SUCH_ROW = "There's no number %s in the list."
NO_FOLDER = "There's no folder at %s."
NOT_LISTED = "%s isn't in the list, and hayfind doesn't index it."
OWN_FOLDER = "%s is hayfind's own folder, which it never reads."
NO_FOLDERS = "No folder is ticked, so hayfind would index none."
ANOTHER = "Another setup is running on this Mac. Go on there, or stop it and run this again."
SOMEBODY = ("Another program wrote hayfind's settings in the meantime, so this setup wrote none. Run `hayfind setup` again "
            "to see them.")
WRITTEN = "Stopped. Your settings are written, but hayfind isn't started. `hayfind setup --load all` finishes it."
STARTING = "Writing the settings and starting hayfind..."
PROBLEMS = "hayfind is set up, but this didn't work:"
EXACT_WHEN = ("Exact search needs no big job: hayfind reads new and changed files every 15 minutes, while the Mac is on "
              "power.")
ENTER = "Press Enter to go on: "
SCANS_SHARE = "About one in %d of your PDFs looks like a scan: it has no searchable text."
SCANS_MOST = "Most of your PDFs look like scans: they have no searchable text."
SCANS_QUESTION = "hayfind can't read scanned PDFs yet; a later version will. Where should their text go then?"
NOW_IS = "Now: %s. Type a number, or Enter to leave it: "
MODEL_NOW = "Search by meaning uses %s."
MODEL_NONE = "Search by meaning is off: hayfind uses exact search only."
BIG_KEPT = "Big jobs are set to never. Enter keeps that."
NOT_CHECKED = "Not checked yet: the index job hasn't answered. " + CHECK_LATER
NOT_CHECKED_ALL = "Not checked yet: the index job hasn't said whether it can read %s. " + CHECK_LATER
CHECKING = "Checking with a run of the index job. This can take a few minutes; Ctrl-C goes on without it."
CLAUDE_FAILED = ("Claude Code: the plugin couldn't be installed. Type these two lines in Claude Code:\n"
                 "  /plugin marketplace add RazorII/claude-plugins\n  /plugin install hayfind@razorii")
OFF_KEEPS = "To delete what hayfind has from there, run this afterwards: hayfind apps off %s"
APP_WORD = {"claude_transcripts": "chats", "apple_notes": "notes", "apple_reminders": "reminders"}
KEPT = "hayfind is set up. Your settings are as they were."
KEEPS = "hayfind is set up on this Mac already. Your settings stay as they are."
DOWNLOADS = "Downloads: %s."
NO_DOWNLOADS = "Downloads: nothing, unless a Python package is missing or out of date."
PACKAGES_TOO = "the Python packages that run the model (%s GB, from PyPI)" % ENV_GB
LOADS = "Loads again: %s."
STAY_OUT = "Not loaded, and stays that way: %s. To load %s: hayfind setup --load %s"
JOB_WORDS = {"index": "the index job", "server": "the search server", "freshness": "the daily check"}
END_NO_JOB = ("hayfind is set up, but its index job isn't loaded, so nothing is indexed yet. To load it: hayfind setup "
              "--load all")
END_NO_SCAN = ("hayfind is set up. The first index starts once %s is there, which checks texts for secrets: brew "
               "install %s")

STAYS = ("Still there, because another program may use it or setup can't tell that this run made it: %s")
NONE_WRITTEN = "Stopped. No settings were written."
HALF = "Your settings are written, but hayfind isn't started: %s. `hayfind setup --load all` finishes it."

# ------------------------------------------------------------------ asking


class Ask(plan.Terminal):
    """The person's terminal, for questions with more answers than yes and no."""

    def __init__(self):
        plan.Terminal.__init__(self, plan.no_terminal("hayfind setup"))

    def say(self, *lines):
        from hayfind.cli import term_text
        self.show(term_text("\n".join(lines)) + "\n")

    def line(self, text):
        """The line typed after `text`, without the spaces around it. What was typed before the question stood there
        doesn't count (TCSAFLUSH), and so nor does the rest of a paste with several lines: each line would answer a
        question nobody has read yet, up to the yes that writes the settings. Stopped for Ctrl-C and the end of the
        input."""
        import termios
        was = termios.tcgetattr(self.fd)
        now = list(was)
        now[3] |= termios.ICANON | termios.ECHO | termios.ISIG
        self.show(text)
        termios.tcsetattr(self.fd, termios.TCSAFLUSH, now)
        try:
            got = b""
            while not got.endswith(b"\n"):
                more = os.read(self.fd, 4096)
                if not more:
                    raise KeyboardInterrupt
                got += more
            return got.decode("utf-8", "replace").strip()
        except KeyboardInterrupt:
            self.show("\n")
            raise Stopped()
        finally:
            termios.tcsetattr(self.fd, termios.TCSANOW, was)

    def yes(self, text, default):
        """The answer to a question of yes or no; Enter means `default`."""
        got = self.line("%s [%s] " % (text, "Y/n" if default else "y/N")).lower()
        while got not in ("", "y", "yes", "n", "no"):
            got = self.line(YES_PLEASE).lower()
        return got[0] == "y" if got else default


def choose(tty, question, answers, default=1, note=None, prompt=None):
    """Shows `question` (its lines), the numbered `answers` and the line `note`, and gives the number the person typed;
    None for Enter, which takes answer `default`, or what `prompt` says it does."""
    tty.say("", *([question] if isinstance(question, str) else question))
    tty.say("", *["  %d. %s" % (i, a) for i, a in enumerate(answers, 1)])
    if note:
        tty.say("", note)
    got = tty.line("\n" + (prompt or "Type a number, or press Enter for %d: " % default))
    while got and not (re.match(r"[0-9]{1,3}\Z", got) and 1 <= int(got) <= len(answers)):
        got = tty.line(NUMBER_PLEASE % len(answers))
    return int(got) if got else None


def _join(items):
    return ", ".join(items)


def _gb(n):
    return "%.1f" % (n / 1e9)

# ------------------------------------------------------------------ the download, beside the screens


GONE_S = 10.0                                                    # for what a killed download started to be gone

FETCH_CODE = r"""import json, os, signal, sys, threading
sys.path.insert(0, sys.argv[1])


def end_with_the_caller():
    try:
        while os.read(0, 64):
            pass
    except OSError:
        pass
    if os.getpgid(0) == os.getpid():
        os.killpg(os.getpid(), signal.SIGKILL)


threading.Thread(target=end_with_the_caller, daemon=True).start()
from hayfind import setup as S
with open(sys.argv[2], encoding="utf-8") as f:
    job = json.load(f)
env = dict(os.environ)
try:
    why = S.make_venv(job["state"], job["uv"], print, None, env, job["notes"])
    problems = [why] if why else S.models_step(job["state"], env, print, job["notes"])
except (S.SetupError, OSError) as e:
    problems = [str(e)]
sys.stdout.flush()
with open(job["done"] + ".new", "w", encoding="utf-8") as f:
    json.dump(problems, f)
os.rename(job["done"] + ".new", job["done"])
"""


class Fetch(object):
    """The packages and the model, downloaded by a program in a session of its own: Ctrl-C here doesn't reach it, and it
    ends with this process, whatever ends that."""

    def __init__(self, run, uv):
        self.run, self.before = run, run.before
        folder = self.before.work
        self.done = os.path.join(folder, "done.json")
        self.log = os.path.join(folder, "log.txt")
        draft = os.path.join(folder, "profile.json")
        _write_json(draft, S.initial_profile(run.choice))
        job = os.path.join(folder, "job.json")
        _write_json(job, {"state": run.state, "uv": uv, "done": self.done, "notes": self.before.notes})
        env = dict(run.env, **{config.ENV_PROFILE: draft, "HF_XET_CACHE": os.path.join(folder, "xet")})
        if not env.get("UV_OFFLINE"):                            # its own downloads go with this run's folder
            env["UV_CACHE_DIR"] = os.path.join(folder, "uv")
        self.p = S.start_beside([sys.executable, "-I", "-B", "-c", FETCH_CODE, str(S.PKG.parent), job], env, self.log)

    def running(self):
        return self.p.poll() is None

    def problems(self):
        """What went wrong, [] when all is there. For a download that has ended."""
        try:
            with open(self.done, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            tail = ""
            with contextlib.suppress(OSError):
                with open(self.log, encoding="utf-8", errors="replace") as f:
                    tail = " ".join(f.read()[-300:].split())
            return ["it ended early%s" % (": " + tail if tail else "")]

    def end(self):
        """Stop it, with everything it started, and wait until all of that is gone: its files are deleted next."""
        killed = self.p.returncode is None
        if killed:
            with contextlib.suppress(OSError):
                os.killpg(self.p.pid, signal.SIGKILL)            # not waited for yet, so the number is still its own
        self.p.wait()
        until = time.monotonic() + GONE_S
        while killed and time.monotonic() < until:
            try:
                os.killpg(self.p.pid, 0)                         # the program that loads the model isn't our child
            except OSError:                                      # gone, or ended and only not collected yet (EPERM)
                break
            time.sleep(0.02)
        with contextlib.suppress(OSError):
            self.p.stdin.close()

    def line(self):
        """SETUP-4's first line, with what is there by now."""
        done, whole = self.before.fetched(), sum(m["bytes"] for m in self.run.to_get)
        if not whole:
            return PACKAGES
        return DOWNLOADING % (_join(m["name"] for m in self.run.to_get), _gb(min(done, whole)), _gb(whole))


def _write_json(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

# ------------------------------------------------------------------ a drive that doesn't answer


class Disk(Looks):
    """The looks the screens take at the folders they list. One that is silent stays so until the setup ends, and it's
    compared by its text."""

    def is_folder(self, path):
        """None when the drive doesn't say."""
        return self.ask(path, lambda: os.path.isdir(path))

    def real(self, path):
        return self.ask(path, lambda: S.real(path), _plainly(path))

    def within(self, path, folder):
        """Is `path` the folder `folder`, or in it? Links count as what they lead to."""
        p, f = self.real(path), self.real(folder)
        return _below(p, f) or _below(_plainly(path), f) if self.far(folder) else S._within(p, f)

    def same(self, a, b):
        """Do both paths name one folder? Letters count as the volume compares them."""
        return self.within(a, b) and self.within(b, a)

    def countable(self, path):
        """Not a silent folder, nor one that holds one, where a count would wait."""
        return not self.far(path) and not any(_below(s, _plainly(path)) or _below(s, self.real(path)) for s in self.silent)

    def access(self, path, env):
        """setup.root_access(). A drive that doesn't answer isn't this Mac's own disk."""
        return "on another volume" if self.far(path) else S.root_access(path, env)


class _Near(object):
    """The Profile `prof` without the folders that are silent, for what looks at each folder a profile names."""

    def __init__(self, prof, run):
        self.prof, self.run = prof, run

    def get(self, key):
        got = self.prof.get(key)
        if key not in ("locations", "roots", "exclude.paths") or not got:
            return got
        return [x for x in got if not self.run.disk.far(config.expand(x["path"] if isinstance(x, dict) else x,
                                                                      self.run.env))]

# ------------------------------------------------------------------ one setup


class Run(object):
    """The choices of one setup. `seen` is the profile that was there (profile_store.read), None on a new Mac."""

    def __init__(self, tty, env=None, seen=None):
        self.tty, self.env, self.seen = tty, S._env(env), seen
        self.state = config.state_home(self.env)
        self.path = S.profile_path(self.env)[0]
        self.prof = seen.profile if seen else config.Profile(config.defaults(), None, (), env=self.env, given={})
        self.choice, self.before, self.fetch, self.lock = None, None, None, None
        self.to_get = []                                         # [{key, name, bytes}] still to download
        self.models_gb = 0.0
        self.was = apps_on(self.prof, seen is None)
        self.sources = dict(self.was)
        self.rows, self.counts, self.sample, self.guess = [], None, None, None
        self.disk, self.unsure = Disk(), []              # `unsure`: what the list would say about a silent drive
        if seen:
            self.big, self.new, _why = config.schedule_in_force(self.prof)
        else:
            self.big, self.new = "idle", "now"
        self.night = self.prof.get("schedule.night")
        self.now = False                                         # build the first index now
        self.first = None                                        # order.first, when the person gave one
        self.scans, self.asked_scans = None, False               # scans.answer, when the person gave one
        self.connect = []
        self.written = False
        self.started = None                                      # does the index job run? None: not tried yet

    @property
    def fresh(self):
        return self.seen is None

    @property
    def exact(self):
        if self.fresh:
            return self.choice["embedder"] is None
        return S.exact_only(self.env)

    # -------------------------------------------------------------- the settings these choices make

    def draft(self):
        """The profile a new Mac gets."""
        from hayfind import profile_store as store
        ticked = [r for r in self.rows if r["ticked"]]
        d = S.initial_profile(self.choice, None, [r["path"] for r in ticked])
        for row, r in zip(d["locations"], ticked):
            if r["skip"]:
                row["skip"] = list(r["skip"])
        d["locations"] += [{"path": r["path"], "index": False} for r in self.left_out()]
        was = config.defaults()["sources"]
        off = {k: v for k, v in self.sources.items() if v != was.get(k)}
        if off:
            d["sources"] = off
        if (self.big, self.new) != ("idle", "now"):
            d = store.with_schedule(d, big=self.big, new=self.new, env=self.env)
        if self.night != self.prof.get("schedule.night"):
            d.setdefault("schedule", {})["night"] = self.night
        if self.first:
            d["order"] = {"first": self.first}
        if self.scans:
            d["scans"] = {"answer": self.scans}
        return d

    def _inside(self, path):
        d = self.disk
        return any(r["ticked"] and not d.same(r["path"], path) and d.within(path, r["path"]) for r in self.rows)

    def left_out(self):
        """The rows the settings leave out: what the person unticked, and what lies in a ticked folder."""
        return [r for r in self.rows if not r["ticked"] and (r["out"] or self._inside(r["path"]))]

    def ops(self):
        """What changes on a Mac that's set up, as plan.py's steps."""
        out = []
        for r in self.rows:
            if r["ticked"] != r["was"] or r["out"] and not r["listed"]:
                out.append(plan.put_row(r["path"], r["ticked"], r["skip"] if r["ticked"] and r["skip"] else None))
        for k, v in self.sources.items():
            if v != self.was[k]:
                out += switch(k, v)
        big, new, _why = config.schedule_in_force(self.prof)
        if (self.big, self.new) != (big, new):
            if big == "off":                             # one key after the other: the first alone is refused from `off`
                out.append(plan.set_key("schedule.policy", "idle"))
            out += [plan.set_key("schedule.big", self.big), plan.set_key("schedule.new", self.new)]
        if self.night != self.prof.get("schedule.night"):
            out.append(plan.set_key("schedule.night", self.night))
        if self.first is not None and self.first != (self.prof.get("order.first") or []):
            out.append(plan.set_key("order.first", self.first))
        if self.scans is not None and self.scans != self.prof.get("scans.answer"):
            out.append(plan.set_key("scans.answer", self.scans))
        return out

# ------------------------------------------------------------------ screen 1: this Mac


def _models(choice, env):
    """(the models a new profile's tier runs, those of them that aren't here), each {key, name, repo, bytes}, or why
    neither can be told."""
    from hayfind import tiers
    import tempfile
    folder = tempfile.mkdtemp(prefix="hayfind-setup-")
    try:
        draft = os.path.join(folder, "profile.json")
        _write_json(draft, S.initial_profile(choice))
        listed, why = S.models_plan(dict(env, **{config.ENV_PROFILE: draft}))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if why:
        raise S.SetupError(why)
    out = [{"key": m["key"], "name": tiers.display_name(m["key"]), "repo": m["repo"], "present": m["present"],
            "bytes": (S.download_fact(m["key"], m["repo"], m["revision"]) or {}).get("bytes", 0)} for m in listed]
    return out, [m for m in out if not m["present"]]


def _mac(env):
    from hayfind import overview, tiers
    total = tiers.memsize_bytes()
    chip = (overview._quiet(overview._tool, "sysctl", "-n", "machdep.cpu.brand_string") or "").strip()
    try:
        free = shutil.disk_usage(S.home_dir(env)).free / 1e9
    except OSError:
        free = None
    if S.is_fake(env) and env.get("_HAYFIND_FREE_DISK_GB"):
        free = float(env["_HAYFIND_FREE_DISK_GB"])
    return {"chip": chip or "Mac", "memory": total, "free": free}


def _tools(run):
    """(the tools that are here, {tool: its two words of MISSING_TOOLS} for those that aren't)."""
    from hayfind import doctor
    found, missing = [], {}
    eff = config.effective(run.prof, env=run.env)
    scanners = [t for t in SCANNERS if eff.get("tools." + t)][:1] or SCANNERS
    one = next((t for t in scanners if _tool_there(doctor, t, eff, run.env)), scanners[0])
    for tool, words in MISSING_TOOLS.items():
        if tool in SCANNERS and tool != one:
            continue
        if _tool_there(doctor, tool, eff, run.env):
            found.append(words[0])
        else:
            missing[tool] = words
    return found, missing


def _tool_there(doctor, tool, eff, env):
    own = eff.get("tools." + tool)
    if own:
        return os.access(own, os.X_OK)
    places = [config.expand(p, env) for p in (eff.get("tools.extra_path") or [])]
    return any(os.access(os.path.join(p, tool), os.X_OK) for p in places + list(TOOL_PLACES))


TOOL_PLACES = ("/usr/bin", "/bin", "/opt/homebrew/bin", "/usr/local/bin")


def _says_own_fact(prof):
    return not prof.get("pages.fetch") and prof.get("notify.backend") != "smtp"


def screen_mac(run):
    from hayfind import __version__, fit, tiers
    tty = run.tty
    mac = _mac(run.env)
    found, missing = _tools(run)
    head = [] if run.fresh else [SET_UP, ""]
    tty.say(*(head + ["hayfind %s: setup, 1 of 5" % __version__, "", "This Mac: %s, %s GB memory, %s GB free disk." % (
        mac["chip"], fit.gb(mac["memory"] / tiers.GIB) if mac["memory"] else "?",
        "%d" % mac["free"] if mac["free"] is not None else "?"),
        "Found: %s.   Not found: %s" % (_join(found) or "none", _join(w[0] for w in missing.values()) or "none")]))
    for name, what in missing.values():
        tty.say(NOT_INSTALLED % (name, what, name))
    tty.say("")
    if not run.fresh:
        sel = tiers.select(run.prof, os.path.join(run.state, "vec"))
        tty.say(MODEL_NONE if sel["exact_only"] else MODEL_NOW % tiers.display_name(_key(sel["main"])))
        if _says_own_fact(run.prof):
            tty.say(OWN_FACT)
        tty.line("\n" + ENTER)
        return
    uv = _screen_model(run, mac)
    if uv is not None:
        start_fetch(run, uv)
        tty.say("", run.fetch.line(), GO_ON)


def _key(main):
    return main if isinstance(main, str) else getattr(main, "key", str(main))


def _screen_model(run, mac):
    """The model part of screen 1. uv's path when the person wants it, None for exact search only."""
    from hayfind import fit, tiers
    tty = run.tty
    if run.choice["embedder"] is None:
        tty.say(run.choice["note"] or "This Mac gets exact search, which needs no model.", OWN_FACT)
        tty.line("\n" + ENTER)
        return None
    run.models, run.to_get = _models(run.choice, run.env)
    run.models_gb = sum(m["bytes"] for m in run.models) / 1e9
    size = sum(m["bytes"] for m in run.to_get)
    tty.say("To search by meaning, hayfind needs a model on this Mac:",
            *[THERE % m["name"] if m["present"] else "  %s, %s GB, from Hugging Face" % (m["name"], _gb(m["bytes"]))
              for m in run.models])
    tty.say("  Python packages to run it, %s GB, from PyPI" % ENV_GB, OWN_FACT)
    f = fit.check(run.choice["embedder"], mac["memory"], tiers.free_gib())
    for text in fit.sentences(f):
        tty.say("", text)
    uv, why = uv_ready(run.env)
    if f.verdict == fit.WONT_RUN:
        why = why or ""
    elif why is None and mac["free"] is not None and mac["free"] < size / 1e9 + ENV_GB:
        why = NO_DISK % (_gb(size + ENV_GB * 1e9), "%.1f" % mac["free"])
    if why is not None:
        if why:
            tty.say("", why)
        if not tty.yes("\n" + EXACT_ONLY, True):
            raise Stopped()
        run.choice = S._tier0(None)
        return None
    if mac["chip"] not in MEASURED:
        tty.say("", NEW_CHIP)
    both = "Download both now" if run.to_get else "Download them now"
    got = tty.line("\n%s, so setup can time the model on this Mac?\nIf you stop later, setup removes what it "
                   "can tell it downloaded, and names what\nit leaves.\n"
                   "[Y/n], or e for exact search only (no download): " % both).lower()
    while got not in ("", "y", "yes", "n", "no", "e"):
        got = tty.line("Type y, n or e: ").lower()
    if got in ("n", "no"):
        raise Stopped()
    if got == "e":
        run.choice = S._tier0(None)
        return None
    return uv


def uv_ready(env):
    """(uv's path, None), or (None, why it can't be used)."""
    try:
        uv = S.resolve_tool("uv", env)
        S.venv_constraints()
        why = S.uv_problem(uv, env) or S.uv_python_problem(uv)
    except S.SetupError as e:
        return None, str(e)
    return (None, why) if why else (uv, None)


def make_home(run, uv=None):
    """The state folder, with a note of what was there before, and this run's own folder in it. What was there is noted
    once this run has the lock and has taken out what a killed setup left. SetupError when another setup is at it."""
    if run.before is not None:
        return
    b = run.before = made.Made(run.state, run.env)
    if not os.path.isdir(run.state):
        os.makedirs(os.path.dirname(run.state) or "/", exist_ok=True)
        with _undisturbed(), contextlib.suppress(FileExistsError):
            os.mkdir(run.state, 0o700)
            b.made_state()
    S.make_state(run.state, S.resolve_tool("tmutil", run.env), _quietly)
    run.lock = made.hold(run.state)
    if run.lock is None:
        run.before = None                                        # it's the other setup's now, whoever made it
        raise S.SetupError(ANOTHER, S.EXIT_REFUSED)
    with _undisturbed():
        b.go_on_from(made.sweep(run.state, run.env, run.path))
    b.look([m["repo"] for m in run.to_get], uv)


def _quietly(*_a):
    pass


def start_fetch(run, uv):
    make_home(run, uv)
    run.before.move_aside()
    run.fetch = Fetch(run, uv)


def fetched(run):
    """Is the model there, so that this Mac can be timed?"""
    return run.fetch is not None and not run.fetch.running() and not run.fetch.problems()


def wait_for_fetch(run):
    """Wait for the download, with a line that counts. When it failed: go on with exact search only, or stop."""
    f, tty = run.fetch, run.tty
    if f is None:
        return
    last = None
    while f.running():
        line = f.line()
        if tty is not None and line != last:
            tty.show("\r\033[K" + line if last else "\n" + line)
            last = line
        time.sleep(0.5)
    if last:
        tty.show("\r\033[K" + f.line() + "\n")
    problems = f.problems()
    if not problems:
        return
    f.end()
    if tty is None:
        raise S.SetupError(FAILED % _join(problems))
    tty.say("", FAILED % _join(problems))
    if not tty.yes(EXACT_ONLY, True):
        raise Stopped()
    with _undisturbed():
        left = run.before.undo(os.path.lexists(run.path))[1]
        os.close(run.lock)
        run.fetch, run.before, run.lock = None, None, None
    run.choice, run.now, run.first, run.sample = S._tier0(None), False, None, None
    if left:
        tty.say("", STAYS % _join(place(p) for p in left))

# ------------------------------------------------------------------ screen 2: apps


APPS = ("claude_transcripts", "apple_notes", "apple_reminders")


def apps_on(prof, fresh):
    """{app: is it on} of the apps screen 2 lists, by their switches' names in the profile. A switch may stand there
    under another name of the app, which counts as well."""
    from hayfind import sources
    if fresh:
        return {k: bool(prof.get("sources." + k)) for k in APPS}
    off = sources.off_sources(prof)
    return {k: sources.SWITCH_KEYS[k] not in off for k in APPS}


def switch(key, on):
    """plan.py's steps that switch an app, as `hayfind apps on` and `off` take them."""
    from hayfind import cmd_more, sources
    return cmd_more._switch(sources.SWITCH_KEYS[key], on)


def switched(p, run):
    """Plan `p` with what each app it switches has in the index, as `hayfind apps` says it."""
    from hayfind import cmd_more, sources
    for i in p.items:
        key = i.get("key", "")[len("sources."):]
        if i["what"] in ("app", "setting") and key in run.sources and run.sources[key] != run.was[key]:
            count = cmd_more._held(sources.SWITCH_KEYS[key], p.after)
            i.update(what="app", value=run.sources[key], n=count.docs.get(sources.SWITCH_KEYS[key], 0) if count else None,
                     pages=count.pages if count else 0)
    return p


def keep_again(run):
    """An app that is switched on again keeps what the index has of it, whatever was answered when it went off."""
    from hayfind import removal, sources
    for k, on in run.sources.items():
        if on and not run.was[k]:
            removal.app_keep(sources.SWITCH_KEYS[k])


def app_rows(run):
    """The apps screen 2 lists, [{key, name, count, needs}]."""
    folder = config.effective(run.prof, env=run.env).get("paths.projects") or "~/.claude/projects"
    folder, n = config.expand(str(folder), run.env), 0
    for d in made.names(folder):
        n += sum(1 for x in made.names(os.path.join(folder, d)) if x.endswith(".jsonl"))
    return [{"key": "claude_transcripts", "name": "Claude Code chats", "count": n, "needs": False},
            {"key": "apple_notes", "name": "Apple Notes", "count": None, "needs": True},
            {"key": "apple_reminders", "name": "Apple Reminders", "count": None, "needs": True}]


def screen_apps(run):
    tty, rows = run.tty, app_rows(run)
    while True:
        on = sum(1 for r in rows if run.sources[r["key"]])
        tty.say("", "Apps to search: 2 of 5", "")
        for i, r in enumerate(rows, 1):
            n = "" if r["count"] is None else "{:,} conversation{}".format(r["count"], "" if r["count"] == 1 else "s")
            tty.say("  %d [%s] %-19s %-23s %s" % (i, "x" if run.sources[r["key"]] else " ", r["name"], n,
                                                  "needs Full Disk Access" if r["needs"] else "no permission needed"))
        tty.say("", "Locked notes are never read.")
        got = tty.line(SWITCH_QUESTION)
        if not got:
            return on
        for x in re.split(r"[\s,]+", got):
            if re.match(r"[0-9]{1,3}\Z", x) and 1 <= int(x) <= len(rows):
                key = rows[int(x) - 1]["key"]
                run.sources[key] = not run.sources[key]
            else:
                tty.say(NO_SUCH_ROW % x)

# ------------------------------------------------------------------ screen 3: folders


def place(path):
    return plan.shown(path)


def _row(run, path, ticked, was=False, listed=False, skip=None, out=False):
    """A folder in the list. `was`: indexed now; `listed`: the profile names it; `out`: left out on purpose."""
    return {"path": path, "ticked": ticked, "was": was, "listed": listed, "skip": list(skip or []), "out": out}


def _vaults(env):
    """The Obsidian vaults the app knows."""
    try:
        with open(config.expand("~/Library/Application Support/obsidian/obsidian.json", env), encoding="utf-8") as f:
            vaults = json.load(f)["vaults"].values()
        return [v["path"] for v in vaults if isinstance(v.get("path"), str) and os.path.isabs(v["path"])]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def _suggestable(run, rows, path):
    """May the list offer this folder? Not one that hayfind wouldn't read, as for a typed one, that is or lies in its own
    folder, or that holds the home folder or hayfind's own; nor one that a folder of `rows` holds, or that the disk says
    nothing about."""
    d = run.disk
    there = d.is_folder(path)
    if there is False or any(d.within(path, r["path"]) for r in rows):
        return False
    if there is None:
        run.unsure.append(NO_ANSWER % place(path))
        return False
    return (not d.within(path, run.state) and not d.within(run.state, path)
            and not d.within(S.home_dir(run.env), path) and _refused(run, path) is None)


def suggest(run):
    """The rows screen 3 begins with, counted: run.rows and run.counts."""
    from hayfind import estimate as E
    env, rows = run.env, []
    if not run.fresh:
        for f in E.indexed_folders(run.prof):
            f = {"path": f} if isinstance(f, str) else f
            rows.append(_row(run, config.expand(f["path"], env), True, True, True, f.get("skip")))
        for f in run.prof.get("locations") or []:
            p = config.expand(f["path"], env)
            if f.get("index") is False and not any(run.disk.same(p, r["path"]) for r in rows):
                rows.append(_row(run, p, False, False, True, f.get("skip"), out=True))
        for p in [r["path"] for r in rows] + run.prof.path_list("exclude.paths", env):
            run.disk.is_folder(p)                        # those a drive doesn't answer for are known from here on
    for raw in USUAL:
        p = config.expand(raw, env)
        if _suggestable(run, rows, p):
            rows.append(_row(run, p, run.fresh and raw not in UNTICKED, skip=INSTALLERS if raw in UNTICKED else None))
    for p in _vaults(env):
        if _suggestable(run, rows, p):
            rows.append(_row(run, S._nfc(os.path.normpath(p)), run.fresh))
    home, more = S.home_dir(env), []
    for n in sorted(made.names(home)):
        p = os.path.join(home, n)
        if not n.startswith(".") and n not in ("Library", "Applications") \
                and not run.disk.ask(p, lambda: os.path.islink(p), True) and _suggestable(run, rows, p):
            more.append(_row(run, S._nfc(p), False))
    run.rows = rows + more
    count(run)
    keep = [c["documents"] is not None and c["documents"] >= MANY for c in run.counts["folders"][len(rows):]]
    run.rows = rows + [r for r, k in zip(more, keep) if k]
    run.counts["folders"] = run.counts["folders"][:len(rows)] + [
        c for c, k in zip(run.counts["folders"][len(rows):], keep) if k]


def _asked(run):
    return [{"path": r["path"], "index": r["ticked"], "skip": r["skip"]} for r in run.rows]


def _prof_now(run):
    if not run.fresh:
        return run.prof
    return config.loads(json.dumps(run.draft()), env=run.env)


def count(run):
    from hayfind import estimate as E
    asked, prof = _asked(run), _prof_now(run)
    here = [run.disk.countable(f["path"]) for f in asked]
    run.counts = got = E.count([f for f, ok in zip(asked, here) if ok],
                               _Near(prof, run) if run.disk.silent else prof, run.env)
    if not all(here):
        some = iter(got["folders"])
        got["folders"] = [next(some) if ok else dict(E._no_numbers(E._list([f])[0], E.CANT_TELL), indexed=r["was"])
                          for f, ok, r in zip(asked, here, run.rows)]
        got["total"]["not_counted"] += sum(1 for f, ok in zip(asked, here) if f["index"] and not ok)
    return got


def recount(run):
    """After a tick changed. The disk is read again only when one folder holds another, whose files count once."""
    ticked, d = [r["path"] for r in run.rows if r["ticked"]], run.disk
    if any(not d.same(a, b) and d.within(a, b) for a in ticked for b in [r["path"] for r in run.rows]):
        count(run)
        return
    from hayfind import estimate as E
    total = collections.Counter()
    for r, c in zip(run.rows, run.counts["folders"]):
        c["ticked"] = r["ticked"]
        if r["ticked"] and c["state"] == E.COUNTED:
            total.update({k: c[k] for k in ("documents", "not_downloaded", "too_big")})
            total.update({(k, i): v[i] for k, v in c["kinds"].items() for i in (0, 1)})
    run.counts["total"] = E._total(run.counts["folders"], total)


def _pace(run):
    """A timing of this Mac: this run's, else the one kept from before."""
    from hayfind import estimate as E
    return run.sample or E.read_pace(run.env)


def _shut(count):
    """How many folders inside this one nobody could look into."""
    return (count["folders_unread"] or 0) + (count["folders_not_downloaded"] or 0)


def folder_lines(run):
    from hayfind import estimate as E
    sample, table = _pace(run), []
    for i, (r, c) in enumerate(zip(run.rows, run.counts["folders"]), 1):
        what, how_long = E.said(c), ""
        if what is None:
            what = "{:,} document{}".format(c["documents"], "" if c["documents"] == 1 else "s")
            packed = E.archives(c)
            if packed:
                what += ", an archive" if c["documents"] == 1 else ", {:,} of them {}".format(
                    packed, "an archive" if packed == 1 else "archives")
            if c["not_downloaded"]:
                what += ", {:,} not downloaded".format(c["not_downloaded"])
            shut = _shut(c)
            if shut:
                what += ", {:,} folder{} in it not counted".format(shut, "" if shut == 1 else "s")
            seconds = E.estimate(c, sample)["seconds"] if sample and c["documents"] else None
            how_long = E.time_words(seconds) if seconds is not None else ""
        table.append(("%3d [%s] %s" % (i, "x" if r["ticked"] else " ", place(r["path"])), what, how_long,
                      "needs Full Disk Access" if run.disk.access(r["path"], run.env) else "no permission needed"))
    wide = [max([len(t[k]) for t in table] or [0]) for k in range(3)]
    return ["   ".join(t[k].ljust(wide[k]) for k in range(3) if wide[k]) + "   " + t[3] for t in table]


def ticked_line(run):
    """SETUP-6's "Ticked: about ..." for the folders, or None when it can't be told."""
    from hayfind import estimate as E
    g = E.estimate(run.counts, _pace(run))
    if g["seconds"]:
        line = "Ticked: about %s of work on this Mac." % E.time_words(g["seconds"])
    elif g["pieces"]:
        line = "Ticked: about %s pieces of text." % E.about(g["pieces"])
    else:
        return None
    ticked = [c for r, c in zip(run.rows, run.counts["folders"]) if r["ticked"]]
    without = ["what isn't counted above"] * any(_shut(c) or E.said(c) for c in ticked) + [
        "the files in archives"] * any(E.archives(c) for c in ticked)
    if without:
        line += " That's without %s." % " and ".join(without)
    return line


def _is_cloud(run, path):
    return run.disk.same(path, config.expand(CLOUD, run.env))


def screen_folders(run, head="Folders to index: 3 of 5"):
    """Screen 3, on its own: lists the folders with their counts and takes the person's changes into run.rows."""
    tty = run.tty
    if run.counts is None:
        tty.say("", COUNTING)
        suggest(run)
    said = run.unsure
    while True:
        lines = [ticked_line(run)]
        ticked = [r["path"] for r in run.rows if r["ticked"]]
        home = [config.expand(p, run.env) for p in ("~/Documents", "~/Desktop")]
        if any(_is_cloud(run, p) for p in ticked) and any(
                run.disk.is_folder(h) and not any(run.disk.same(h, t) for t in ticked) for h in home):
            lines.append(CLOUD_ALONE)
        if any(c["not_downloaded"] for c in run.counts["folders"]):
            lines.append(NEVER_FETCHED)
        if not ticked:
            lines.append(NO_FOLDERS)
        lines = [x for x in lines if x]
        tty.say("", head, "", *(folder_lines(run) + ([""] + lines if lines else []) + [
            "", ALWAYS_OUT, OUT_UNLESS] + said))
        got = tty.line(FOLDER_QUESTION)
        if not got:
            return
        said = _switch(run, got)


def _switch(run, text):
    """What the person typed on screen 3, done. The lines to say about it."""
    words = re.split(r"[\s,]+", text)
    if all(re.match(r"-?[0-9]{1,3}\Z", x) for x in words if x):
        said = []
        for x in filter(None, words):
            i = int(x.lstrip("-"))
            if not 1 <= i <= len(run.rows):
                said.append(NO_SUCH_ROW % i)
                continue
            said += _tick(run, run.rows[i - 1], False if x.startswith("-") else not run.rows[i - 1]["ticked"])
        recount(run)
        return said
    out = text.startswith("-")
    typed = text[1:].strip() if out else text
    path = typed_path(typed, run.env, run.disk)
    there = run.disk.is_folder(path)
    if there is False:
        return [NO_FOLDER % place(path)]
    row = next((r for r in run.rows if run.disk.same(r["path"], path)), None)
    if run.disk.within(path, run.state):
        return [OWN_FOLDER % place(path)]
    if row is not None:
        said = _tick(run, row, not out)
        recount(run)
        return said
    if there is None:
        return [NO_ANSWER % place(path)]
    if out and not run._inside(path):
        return [NOT_LISTED % place(path)]
    if not out:
        why = _refused(run, path)
        if why:
            return [why]
    row = _row(run, path, not out, out=out,
               skip=INSTALLERS if not out and run.disk.same(path, config.expand("~/Downloads", run.env)) else None)
    run.rows.append(row)
    count(run)
    return []


def _tick(run, row, ticked):
    if ticked and not row["ticked"] and not (row["was"] and run.disk.far(row["path"])):
        why = NO_ANSWER % place(row["path"]) if run.disk.far(row["path"]) else _refused(run, row["path"])
        if why:
            return [why]
    changed, row["ticked"] = row["ticked"] != ticked, ticked
    row["out"] = not ticked
    downloads = run.disk.same(row["path"], config.expand("~/Downloads", run.env))
    return [IN_DOWNLOADS] if ticked and changed and downloads and row["skip"] else []


def _refused(run, path):
    """Why hayfind wouldn't read a folder the person adds, or None."""
    from hayfind import locations as L
    prof = config.loads(json.dumps({"contract": config.CONTRACT, "contract_version": config.NEWEST_VERSION,
                                    "locations": [{"path": path, "index": True}], "id_roots": [path]}), env=run.env)
    rules = L.Rules(L.settings(prof.get, run.env))
    here = rules.follow(path)
    if here.refused:
        return plan._never(path)
    a = rules.read(here.stored, is_dir=True)
    if a.known and not a.yes:
        return S._still_out(place(path), a, S.prof_marker(run.prof.data if not run.fresh else {}))
    return None


def typed_path(text, env, disk):
    """The folder a person typed or dragged into the window: with quotes around it, a backslash before a space, or a
    slash at its end."""
    text = text.strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]
    elif "\\" in text:
        whole = config.expand(text, env)
        if not disk.ask(whole, lambda: os.path.lexists(whole)):
            text = re.sub(r"\\(.)", r"\1", text)
    return S._nfc(os.path.normpath(os.path.abspath(config.expand(text, env))))

# ------------------------------------------------------------------ screen 4: when


def take_time(run):
    """Time this Mac with a few files of the ticked folders, once the model is there. run.guess is the estimate."""
    from hayfind import estimate as E
    if run.fresh and run.sample is None and fetched(run) and any(r["ticked"] for r in run.rows):
        run.tty and run.tty.say("", TIMING)
        with contextlib.suppress(OSError):
            got = E.take_sample(run.counts, _prof_now(run), run.env)
            run.sample = got if got.get("kinds") else None
    run.guess = E.estimate(run.counts, _pace(run)) if run.counts else {"seconds": None, "pieces": None, "documents": None}


def scans_found(run):
    """(PDFs, those without text) in the ticked folders, or None when nobody knows: on a new Mac in the sample that
    timed it, else in the index. A PDF that couldn't be converted, as an encrypted one, isn't among the second."""
    if run.fresh:
        pdf = ((run.sample or {}).get("kinds") or {}).get("pdf") or {}
        return (pdf["files"], pdf["no_text"]) if pdf.get("files") else None
    from hayfind import overview
    ticked = {r["path"].rstrip("/") for r in run.rows if r["ticked"]}
    if run.disk.silent:                                  # by what the last index run found, without a look
        db = overview._index()
        pdfs = overview._pdfs(overview.rules(run.prof, False, db), db)
        if db is not None:
            db.close()
    else:
        pdfs = overview.pdfs_of(run.prof)
    got = [n for path, n in pdfs.items() if path.rstrip("/") in ticked]
    return (sum(n for n, _empty in got), sum(n for _n, n in got)) if got else None


def ask_scans(tty, found=None, now=None, fresh=False):
    """The question about scanned PDFs: "index", "pdf" or "none", or None to leave the setting as it is. Writes
    nothing. `found` is scans_found()'s answer; without scans in it the question begins without a word on them. `now` is
    today's scans.answer. Enter leaves that, and on a new Mac (`fresh`) takes the first answer."""
    pdfs, empty = found or (0, 0)
    lead = "" if not empty else SCANS_MOST if empty * 2 > pdfs else SCANS_SHARE % int(round(pdfs / float(empty)))
    got = choose(tty, (lead + " " + SCANS_QUESTION).strip(), SCANS_ANSWERS, note=SCANS_NOTE,
                 prompt=None if fresh else NOW_IS % plan.SCANS_SAID[now])
    return config.SCANS[got - 1] if got else config.SCANS[0] if fresh else None


def screen_scans(run):
    """The end of screen 3: asked once, when scans are known to be in a ticked folder. On a new Mac that's known when
    the model is there, which can be as late as the plan."""
    found = None if run.asked_scans else scans_found(run)
    if found and found[1]:
        run.asked_scans = True
        run.scans = ask_scans(run.tty, found, run.prof.get("scans.answer"), run.fresh)


def _night_words(run):
    from hayfind import when
    return when.hours(run.night)


def screen_when(run):
    from hayfind import estimate as E, when
    tty = run.tty
    if run.fresh:
        take_time(run)
    else:
        run.guess = E.estimate(run.counts, _pace(run))
    screen_scans(run)
    tty.say("", "When: 4 of 5")
    if run.exact:
        tty.say("", EXACT_WHEN)
        tty.line("\n" + ENTER)
        return
    g = run.guess
    if g["pieces"]:
        text = "The first index reads about %s pieces of text." % E.about(g["pieces"])
        if g["seconds"] is not None:
            text += " On this Mac that's about %s of work." % E.time_words(g["seconds"])
        text += " When should it run?"
    elif run.fresh:
        text = "When should the first index run?"
    else:
        text = "When should big jobs run, such as the first index?"
    asked = [False]
    answers = list(BIG if run.fresh else BIG[:2])
    if not run.fresh:
        answers[1] = NEW_NIGHT % _night_words(run) if run.big == "night" else answers[1]
    now = {"idle": 1, "night": 2}.get(run.big)
    lines = [text] if now else [text, BIG_KEPT]
    got = choose(tty, lines, answers, now or 1, prompt=None if now else "Type a number, or press Enter to keep it: ")
    if got is not None:
        run.now = got == 3
        run.big = "night" if got == 2 else "idle"
        if run.new == "off":                             # it went with the old "off"; Enter below means the first
            run.new = "now"
        if got == 2:
            ask_hours(run, asked)
    night = NEW_NIGHT % _night_words(run) if "night" in (run.big, run.new) else NEW_NIGHT_ASK
    if not run.fresh and run.big == run.new and run.big in ("never", "off"):
        return
    got = choose(tty, NEW_QUESTION, list(NEW) + [night], {"now": 1, "idle": 2, "night": 3}.get(run.new, 1))
    if got is not None:
        run.new = ("now", "idle", "night")[got - 1]
        if got == 3 and not asked[0]:
            ask_hours(run, asked)
    if asked[0]:
        note = when.sleep_note(run.env)
        if note:
            tty.say("", note)
    if run.fresh and (g["seconds"] is None or g["seconds"] >= LONG_S) or not run.fresh and run.prof.get("order.first"):
        ask_first(run)


def ask_hours(run, asked):
    """SETUP-20: the night hours, one pair for everything that works at night."""
    from hayfind import scheduler, when
    tty = run.tty
    asked[0] = True
    quiet = run.prof.get("schedule.quiet_hours")
    while True:
        old = run.night.split("-", 1)
        tty.say("", HOURS)
        got = [_ask_time(tty, "  %s [%s]: " % (word, t), t) for word, t in (("From ", old[0]), ("Until", old[1]))]
        spec = "-".join(got)
        if got[0] == got[1]:
            tty.say(when.EQUAL)
        elif (scheduler._minutes(got[1]) - scheduler._minutes(got[0])) % 1440 < scheduler.NIGHT_MIN:
            tty.say(when.LENGTH)
        elif quiet and scheduler.quiet_covers(quiet, spec):
            tty.say(when.CLASH_NIGHT % when.hours(quiet))
        else:
            run.night = spec
            tty.say(AT_NIGHT % when.hours(spec) + ("" if got == old else CHANGE_LATER))
            return


def _ask_time(tty, text, now):
    got = tty.line(text)
    while got:
        m = re.match(r"(\d{1,2})[:.](\d\d)\Z", got)
        if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
            return "%02d:%s" % (int(m.group(1)), m.group(2))
        got = tty.line(RETYPE % now)
    return now


def ask_first(run):
    """What search by meaning gets ready first. Enter keeps the suggestion, or today's choice, and writes nothing."""
    from hayfind import order
    tty = run.tty
    now = [] if run.fresh else run.prof.get("order.first") or []
    tty.say("", order.comes(now) if now else FIRST_QUESTION)
    text = FIRST_ANSWER
    while True:
        got = tty.line(text)
        if not got:
            return
        try:
            value = order.parse(got)
            value = value if isinstance(value, list) else [value]
            value = [x.lower() if isinstance(x, str) and x.lower() in order.WORDS else x for x in value]
            why = order.wrong(value) or _not_on(run, value)
        except ValueError as e:
            why = "has %s that don't fit" % e
        if not why:
            run.first = value
            tty.say(order.comes(value))
            return
        tty.say(FIRST_WRONG % why)


def _not_on(run, value):
    """A kind that is switched off can't come first."""
    from hayfind import order, sources
    keys = {s: k for k, s in sources.SWITCH_KEYS.items()}
    for source, word, _turn in order.KINDS:
        if word in value and source in keys and keys[source] in run.sources and not run.sources[keys[source]]:
            return "names %s, which are switched off" % word
    return None

# ------------------------------------------------------------------ screen 5: the plan


def _numbers(key):
    """How many numbers a vector of this model holds."""
    from hayfind import models
    return models.MODELS[key]["dim"]


def _waiting(run):
    """The names of what only a job with Full Disk Access can read."""
    out = [place(r["path"]) for r in run.rows if r["ticked"] and run.disk.access(r["path"], run.env)]
    return out + [r["name"] for r in app_rows(run) if r["needs"] and run.sources[r["key"]]]


def plan_lines(run):
    """SETUP-11's table."""
    from hayfind import estimate as E
    g = run.guess or {}
    work = ", about %s of work" % E.time_words(g["seconds"]) if g.get("seconds") else ""
    ticked = [place(r["path"]) for r in run.rows if r["ticked"]]
    out = [place(r["path"]) for r in run.left_out()]
    apps = [r["name"] for r in app_rows(run) if run.sources[r["key"]]]
    night = "at night, %s" % _night_words(run)
    lines = [("Index", _join(ticked) or "no folder"),
             ("Leave out", _join(out + ["and hayfind's defaults"]) if out else "hayfind's defaults"),
             ("Apps", _join(apps) or "none"),
             S.NAMES_ON]
    if run.exact:
        lines.append(("New files", "every 15 minutes, on power"))
    else:
        lines.append(("First index", "now%s" % work if run.now else night + work if run.big == "night" else
                      "when you're away and the Mac is on power" + work))
        lines.append(("New files", {"now": "within 15 minutes, on power", "idle": "when you're away from the Mac",
                                    "night": night}[run.new]))
        if run.first:
            lines.append(("Ready first", _join(run.first)))
        if "night" in (run.big, run.new):
            lines.append(("Change the hours", "later with hayfind schedule set night=FROM-TO --apply"))
    if run.scans:
        lines.append(("Scans", plan.scans_line(run.scans)))
    disk = []
    if g.get("pieces"):
        size = g["pieces"] * (TEXT_BYTES + (0 if run.exact else VECTOR_BYTES * _numbers(run.choice["embedder"])))
        disk.append("about %s GB for the index" % max(0.1, round(size / 1e9, 1)))
    if not run.exact:
        disk.append("%.1f GB for the model (downloaded)" % run.models_gb)
    if disk:
        lines.append(("On this disk", _join(disk)))
    lines.append(("In the background", "three jobs: the index every 15 minutes, the search server when a search asks, a "
                                       "daily check"))
    waiting = _waiting(run)
    if waiting:
        lines.append(("Permission", "Full Disk Access for the index job. Waiting for it: %s" % _join(waiting)))
    return ["%-18s %s" % x for x in lines]


def screen_plan(run):
    """Shows the plan and asks. True for the yes; run.connect holds the apps to connect."""
    tty = run.tty
    wait_for_fetch(run)
    if run.sample is None:
        take_time(run)
    screen_scans(run)
    tty.say("", "The plan: 5 of 5", "", *plan_lines(run))
    apps = apps_found(run.env)
    run.connect = apps if apps and tty.yes("\n" + CONNECT % _join(apps) + (
        CONNECT_GETS if "Claude Code" in apps else ""), False) else []
    return tty.yes("\n" + WRITE, True)


def screens(run):
    """All five. True for a yes on the last one. On a Mac that's set up the fifth is change()'s."""
    screen_mac(run)
    screen_apps(run)
    screen_folders(run)
    screen_when(run)
    return screen_plan(run) if run.fresh else None

# ------------------------------------------------------------------ the apps that can search with hayfind


def _app(name, env):
    folders = [env["_HAYFIND_APPS_DIR"]] if env.get("_HAYFIND_APPS_DIR") else [] if S.is_fake(env) else [
        "/Applications", config.expand("~/Applications", env)]
    return any(os.path.isdir(os.path.join(d, name)) for d in folders)


def _claude(env):
    """Claude Code's command, or None."""
    if S.is_fake(env):
        return env.get("_HAYFIND_CLAUDE")
    return shutil.which("claude", path=env.get("PATH")) or next(
        (p for p in (config.expand("~/.local/bin/claude", env), "/opt/homebrew/bin/claude", "/usr/local/bin/claude")
         if os.access(p, os.X_OK)), None)


def apps_found(env):
    return [name for name, there in (("Claude Code", _claude(env)), ("Claude Desktop", _app("Claude.app", env)),
                                     ("Osaurus", _app("Osaurus.app", env))) if there]


def _claude_desktop(run):
    """Opens the extension with Claude Desktop, from the state folder, where it stays: the app reads it at the click on
    Install. When it can't be made or opened, the lines for the app's settings file. Either way the app's searches count
    as the person's from now on, as after `hayfind mcp connect claude-desktop`, without that command's line about it."""
    from hayfind import cmd_mcp
    with contextlib.redirect_stderr(io.StringIO()):
        cmd_mcp.add_asker("claude-desktop", run.env)
    with contextlib.suppress(cmd_mcp.ConnectError, OSError):
        if cmd_mcp.open_extension(os.path.join(run.state, "state"), env=run.env):
            return [CLAUDE_DESKTOP_OPENED]
    try:
        return [CLAUDE_DESKTOP, cmd_mcp.claude_desktop_block(*cmd_mcp.command_line())]
    except cmd_mcp.ConnectError as e:
        return [CLAUDE_DESKTOP, str(e)]


def connect(run):
    """Connect the apps the person said yes to. The lines to show about each."""
    out = []
    if "Claude Code" in run.connect:
        claude = _claude(run.env)
        good = claude and all(S._run([claude, "plugin"] + args, timeout=180, env=run.env)[0] == 0 for args in (
            ["marketplace", "add", "RazorII/claude-plugins"], ["install", "hayfind@razorii"]))
        out.append(CLAUDE_CODE if good else CLAUDE_FAILED)
    if "Claude Desktop" in run.connect:
        out += _claude_desktop(run)
    if "Osaurus" in run.connect:
        out.append(OSAURUS)
    return out

# ------------------------------------------------------------------ after the yes


# What needs hayfind.common, which reads the settings when it's imported: in a program of its own, once they're written.
AFTER_CODE = r"""import json, sys
sys.path.insert(0, sys.argv[1])
what, since = sys.argv[2], float(sys.argv[3])
if what == "build":
    from hayfind import when
    out = when.build_now()
elif what == "page":
    from hayfind import overview
    out = overview.lines(overview.gather())
elif what == "search":
    from hayfind import common, doctor
    out = doctor.search_check(common, start=True)
else:
    from hayfind import overview
    out = None
    db = overview._index()
    if db is not None:
        got, at, end = overview._job(db)
        if end is not None and overview._time(at).timestamp() >= since:
            out = {"sources": got, "folders": [[p, state] for p, state, _r, when_ in overview._extra(db, "folder_states")
                                               if overview._time(when_).timestamp() >= since]}
print(json.dumps(out))
"""


def after(what, env, since=0.0, timeout=120):
    """What AFTER_CODE's `what` answers, None when it couldn't be asked."""
    rc, out, _err = S._run([sys.executable, "-I", "-B", "-c", AFTER_CODE, str(S.PKG.parent), what, repr(float(since))],
                           timeout=timeout, env=env)
    try:
        return json.loads(out.splitlines()[-1]) if rc == 0 else None
    except (ValueError, IndexError):
        return None


def put_up(run, venv, kinds=labels.KINDS):
    """setup's own steps from the written settings on: logs, GPU lock folder, deploy, with `venv` the packages and the
    models, and the jobs of `kinds`. Returns what didn't work."""
    env, state, problems = run.env, run.state, []
    os.makedirs(config.log_dir(env), exist_ok=True)
    prof = config.load(env=env)
    lock = S.lock_dir(prof, env)
    if lock:
        S.check_lock_dir(lock, env)
        why = S.make_lock_dir(lock, _quietly)
        problems += [why] if why else []
    prefix = prof.get("launchd.label_prefix")
    hooks, hook_problems = S.setup_hooks(prof, env)
    problems += ["setup hook: %s" % p for p in hook_problems]
    whats_new.note(env)                                  # before the copy that says what was here can go
    rc, out = S.deploy(env)
    if rc != 0:
        problems.append("deploy.sh exited %d: %s" % (rc, " ".join(out[-300:].split())))
    if venv:
        why = S.make_venv(state, S.resolve_tool("uv", env), _quietly, None, env)
        with open(os.devnull, "w") as nowhere:                   # the downloader's own answer is a path
            problems += [why] if why else S.models_step(state, env, _quietly, stdout=nowhere)
    rendered = S.apply_job_hooks(S.render_all(state, env, prefix), hooks, state, env)
    S.write_rendered(state, rendered)
    if run.now:
        why = after("build", env)
        problems += [why] if why else []
    bad = []
    if kinds:
        S.check_before_load(hooks, hook_problems, list(kinds), state, env)
        bad = S.load_agents(list(kinds), rendered, state, S.resolve_tool("launchctl", env), env, _quietly)
    run.started = "index" in kinds and not any(p.startswith(rendered["index"][0] + ": ") for p in bad)
    return problems + bad


def install(run):
    """The settings, written, and hayfind started. False when another program wrote some first; nothing is then this
    run's. SetupError and OSError before the settings are written leave the undoing to the caller."""
    make_home(run)
    draft = run.draft()
    with _undisturbed():
        run.before.writing()
        if not S.write_profile(run.path, draft, run.env):
            run.before.not_written()
            return False
        run.written = True
        whats_new.note_new_mac(run.env)
    if run.sample:
        from hayfind import estimate as E
        with contextlib.suppress(OSError):
            E.keep_pace(run.sample, run.env)
    run.before.done()
    if run.lock is not None:
        os.close(run.lock)
        run.lock = None
    return True


def starts(run):
    """{WHEN} of the last screen."""
    if run.exact:
        return "within 15 minutes, while the Mac is on power"
    if run.now:
        return "now"
    return "at night, %s" % _night_words(run) if run.big == "night" else "when you're away and the Mac is on power"


def end_line(run):
    """The sentence hayfind is set up with: when the first index starts, or what it waits for."""
    if not run.started:
        return END_NO_JOB
    gone = [t for t in SCANNERS if t in _tools(run)[1]]
    return END_NO_SCAN % (gone[0], gone[0]) if gone else END % starts(run)


def finish(run):
    """Everything after the settings are written, with the grant and the last page."""
    tty = run.tty
    tty.say("", STARTING)
    problems = put_up(run, False)
    for text in connect(run):
        tty.say("", text)
    grant(run)
    if problems:
        tty.say("", PROBLEMS, *["  - " + p for p in problems])
    tty.say("", end_line(run))
    page = after("page", run.env)
    if page:
        tty.say("", *page)
    found = after("search", run.env)
    if found and found[0] in ("fail", "warn"):
        tty.say("", found[1])
    tty.say("", TRY % "invoice")
    return S.EXIT_FAILED if problems else S.EXIT_OK

# ------------------------------------------------------------------ Full Disk Access

SETTINGS_PANE = "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"
SMALL = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")


def _how_many(n):
    return SMALL[n] if n < len(SMALL) else "%d" % n


def grant(run):
    """SETUP-13: asks for Full Disk Access when something ticked needs it, and proves it with a run launchd starts."""
    waiting, tty = _waiting(run), run.tty
    if not waiting:
        return
    folders = sum(1 for r in run.rows if r["ticked"] and run.disk.access(r["path"], run.env))
    n, all_folders = len(waiting), folders == len(waiting)
    noun = ("folder" if n == 1 else "folders") if all_folders else ("place" if n == 1 else "places")
    head = "%s %s %s Full Disk Access: %s." % (_how_many(n), noun, "needs" if n == 1 else "need", _join(waiting))
    rest = "this one waits" if n == 1 else "these %s wait" % _how_many(n).lower()
    tty.say("", head, "", "macOS gives it to a program, not to a folder. hayfind's index job runs under %s, so the switch "
            "is for %s. %s" % (PROGRAM, PROGRAM, WHAT_ELSE), "",
            "System Settings opens now. Turn on %s, then come back here. If it isn't in the list, press + and choose %s."
            % (PROGRAM, PROGRAM))
    if not S.is_fake(run.env):
        S._run(["/usr/bin/open", SETTINGS_PANE], timeout=20)
    try:
        got = tty.line("Press Enter when it's done, or s to skip. If you skip, hayfind indexes the other folders and %s. "
                       % rest).lower()
    except Stopped:                                              # hayfind runs by now: there's only this to leave out
        return
    if got in ("s", "skip"):
        return
    if not run.started:                                          # no job that could answer
        tty.say("", NOT_CHECKED)
        return
    tty.say("", CHECKING)
    try:
        answer = ask_job(run)
    except KeyboardInterrupt:
        answer = None
    tty.say("", *grant_lines(run, answer, waiting, noun))


def ask_job(run, wait_s=GRANT_WAIT_S, every_s=5):
    """What the index job could read, from a run launchd starts now (a run from this terminal would only prove what
    Terminal may read). None when no such run has ended after `wait_s`."""
    prefix = config.load(env=run.env).get("launchd.label_prefix")
    since = float(int(time.time()))
    with open(os.path.join(run.state, "run", "manual-run"), "w", encoding="utf-8") as f:
        f.write("verify\n")
    S._run([S.resolve_tool("launchctl", run.env), "kickstart", "gui/%d/%s" % (os.getuid(), labels.label("index", prefix))],
           timeout=30)
    end = time.time() + wait_s
    while time.time() < end:
        got = after("access", run.env, since, timeout=30)
        if got:
            return got
        time.sleep(every_s)
    return None


def grant_lines(run, answer, waiting, noun):
    """What SETUP-13 says once the job has answered, or hasn't."""
    if not answer:
        return [NOT_CHECKED]
    kinds = {"apple_notes": "note", "apple_reminders": "reminder"}
    said = [(place(r["path"]), next((state for p, state in answer["folders"] if run.disk.same(p, r["path"])), None))
            for r in run.rows
            if r["ticked"] and run.disk.access(r["path"], run.env)]
    said += [(r["name"], answer["sources"].get(kinds[r["key"]])) for r in app_rows(run)
             if r["needs"] and run.sources[r["key"]]]
    denied = [name for name, state in said if state == "denied"]
    if denied:
        return ["The index job still can't read %s. Turn on %s under System Settings > Privacy & Security > Full Disk "
                "Access. %s" % (_join(denied), PROGRAM, CHECK_LATER)]
    silent = [name for name, state in said if state not in ("ok", "evicted", "left_out")]
    if silent:                                                   # no word about a place isn't a yes
        return [NOT_CHECKED_ALL % _join(silent)]
    n = len(waiting)
    return ["Checked: the index job can read %s." % (
        "the %s" % noun if n == 1 else "both %s" % noun if n == 2 else "all %s %s" % (_how_many(n).lower(), noun))]

# ------------------------------------------------------------------ the commands


def stop(run):
    """Take out what this run made. The lines to say about it."""
    if run.fetch is not None:
        run.fetch.end()
    said, left = NOTHING_WAS_CHANGED, []
    if run.before is not None:
        somebody = os.path.lexists(run.path)
        size, left = run.before.undo(somebody)
        if somebody:
            said = SOMEBODY
        elif size:
            said = STOPPED % (_gb(size) + " GB" if size >= 5e7 else "less than 0.1 GB")
        elif left:
            said = NONE_WRITTEN
        run.before = None
    if run.lock is not None:
        os.close(run.lock)
        run.lock = None
    return [said] + ([STAYS % _join(place(p) for p in left)] if left else [])


SIGNALS = (signal.SIGINT, signal.SIGHUP, signal.SIGTERM)


@contextlib.contextmanager
def _signals(run):
    """A closed window or a kill ends setup the way Ctrl-C does, so that it can take out what it made. On a new Mac
    the first one is the last that counts until the settings are written: a second would come in the way of that."""
    def on(_n, _f):
        if run.fresh and not run.written:
            for n in SIGNALS:
                signal.signal(n, signal.SIG_IGN)
        raise KeyboardInterrupt
    was = {n: signal.signal(n, on) for n in SIGNALS if signal.getsignal(n) != signal.SIG_IGN}
    try:
        yield
    finally:
        for n, h in was.items():
            signal.signal(n, h)


@contextlib.contextmanager
def _undisturbed():
    """While what this run made is taken out, no signal stops that halfway."""
    was = {n: signal.signal(n, signal.SIG_IGN) for n in SIGNALS}
    try:
        yield
    finally:
        for n, h in was.items():
            signal.signal(n, h)


def _tell(run, *lines):
    """Lines for the person; a window that's gone is no reason to stop."""
    if run.tty is None:
        for x in lines:
            print(x)
        return
    with contextlib.suppress(OSError):
        run.tty.say(*lines)


def begin(tty, env=None):
    """A Run, once nothing speaks against a setup on this Mac. SetupError says what does."""
    from hayfind import profile_store as store
    env = S._env(env)
    S.check_test_home(env)
    state = config.state_home(env)
    for tool in ("tmutil", "launchctl"):
        S.resolve_tool(tool, env)
    path, named = S.profile_path(env)
    S.check_state_place(state, env)
    if not os.path.lexists(path):
        if named:
            raise S.SetupError("the profile %s names (%s) doesn't exist: create it, or unset %s for the default %s" % (
                config.ENV_PROFILE, path, config.ENV_PROFILE, config.DEFAULT_PATH), S.EXIT_USAGE)
        run = Run(tty, env)
        run.choice = S.choose_tier(S.memsize())
        return run
    seen = store.read(env=env)
    if seen.profile is None:
        raise S.SetupError("the profile can't be used: %s" % seen.error, S.EXIT_REFUSED)
    return Run(tty, S.jobs_env(env, seen.profile.get("launchd.label_prefix")), seen)


def _new(run, ask):
    """A new Mac: `ask()` gives the yes, then the settings are written and hayfind starts."""
    try:
        try:
            if not ask():
                raise Stopped()
            if not install(run):
                raise Stopped()
        except (Stopped, KeyboardInterrupt):
            if run.written:
                raise KeyboardInterrupt
            with _undisturbed():
                _tell(run, "", *stop(run))
            return EXIT_NONE
        except BaseException:
            if not run.written:
                with _undisturbed():
                    left = stop(run)[1:]
                    if left:
                        _tell(run, "", *left)
            raise
        return finish(run) if run.tty is not None else _finish_quietly(run)
    except (Stopped, KeyboardInterrupt):
        if run.written:
            _tell(run, "", WRITTEN if run.started is None else end_line(run))
        else:                                                    # it came just before the undoing began
            with _undisturbed():
                _tell(run, "", *stop(run))
        return EXIT_NONE
    except (S.SetupError, config.ProfileError, OSError) as e:
        if not run.written:
            raise
        _tell(run, "", HALF % str(e).rstrip("."))
        return S.EXIT_FAILED


def change(run, head="The plan: 5 of 5", who="hayfind setup", failed=None):
    """The fifth screen on a Mac that's set up: what changes, and a yes to it."""
    from hayfind import scheduler
    big = config.schedule_in_force(run.prof)[0]
    off = [k for k in APPS if run.was[k] and not run.sources[k]]

    def make():
        ops = run.ops()
        if any(op["op"] != "set" for op in ops):         # by the answers the screens had
            plan.answering(run.env, run.prof.data or {}, looks=run.disk)
        return switched(plan.build(ops, run.env), run)
    rc = plan.run(make, who, who, always=True,
                  head=lambda _p: [head, ""], env=run.env, before=lambda: keep_again(run),
                  foot=lambda _p: [OFF_KEEPS % APP_WORD[k] for k in off], failed=failed)
    if rc == S.EXIT_OK and big != run.big:                       # an answer to "Build it now" from before is taken back
        with contextlib.suppress(OSError, config.ProfileError):
            scheduler.stop_build(config.effective(config.load(env=run.env), env=run.env))
    return rc


def cmd_setup_ask():
    """`hayfind setup` alone, in a terminal."""
    def go():
        with Ask() as tty:
            run = begin(tty)
            if run.fresh:
                with _signals(run):
                    return _new(run, lambda: screens(run))
            rc = whats_new.before_setup(tty, run.env)            # after an upgrade
            if rc is not None:
                return rc
            run = begin(tty)                                     # with what was changed there
            try:
                screens(run)
            except (Stopped, KeyboardInterrupt):
                tty.say("", NOTHING_WAS_CHANGED)
                return EXIT_NONE
            if not run.ops():
                tty.say("", NOTHING_CHANGED)
                return S.EXIT_OK
        return change(run)
    return _errors(go)


def _errors(go):
    try:
        return go()
    except plan.Sorry as e:
        sys.stderr.write("hayfind setup: %s\n" % e)
        return e.code
    except (S.SetupError, config.ProfileError) as e:
        sys.stderr.write("hayfind setup: %s\n" % e)
        return getattr(e, "code", S.EXIT_FAILED) if isinstance(e, S.SetupError) else S.EXIT_REFUSED
    except OSError as e:
        sys.stderr.write("hayfind setup: %s\n" % e)
        return S.EXIT_FAILED
    except KeyboardInterrupt:
        sys.stderr.write("\n")
        return EXIT_NONE

# ------------------------------------------------------------------ setup --yes


def _defaults(run):
    """What five times Enter answers on a new Mac, said before it's done."""
    suggest(run)
    uv = None
    if run.choice["embedder"] is not None:
        uv, why = uv_ready(run.env)
        if why:
            raise S.SetupError(why)
        run.models, run.to_get = _models(run.choice, run.env)
        run.models_gb = sum(m["bytes"] for m in run.models) / 1e9
        free, size = _mac(run.env)["free"], sum(m["bytes"] for m in run.to_get)
        if free is not None and free < size / 1e9 + ENV_GB:
            raise S.SetupError(NO_DISK % (_gb(size + ENV_GB * 1e9), "%.1f" % free))
        if _wont_run(run):
            run.choice, uv = S._tier0(None), None
    take_time(run)
    said = ["The plan:", ""] + plan_lines(run) + run.unsure
    print("\n".join(said).replace(" (downloaded)", ""))
    sys.stdout.flush()
    if uv:
        print("\n" + DOWNLOADS % _join(["%s (%s GB)" % (m["name"], _gb(m["bytes"])) for m in run.to_get]
                                       + [PACKAGES_TOO]))
        sys.stdout.flush()
        start_fetch(run, uv)
        wait_for_fetch(run)
    return True


def _wont_run(run):
    from hayfind import fit, tiers
    return fit.check(run.choice["embedder"], tiers.memsize_bytes(), tiers.free_gib()).verdict == fit.WONT_RUN


def _finish_quietly(run):
    problems = put_up(run, False)
    return _report(run, problems, end_line(run))


def _report(run, problems, good):
    if problems:
        print("\n".join([PROBLEMS] + ["  - " + p for p in problems]))
        return S.EXIT_FAILED
    print(good)
    waiting = _waiting(run) if run.fresh else []                 # a Mac that's set up may have it already
    if waiting:
        print("Full Disk Access for %s. Waiting for it: %s" % (PROGRAM, _join(waiting)))
    return S.EXIT_OK


def cmd_setup_yes(a):
    """`hayfind setup --yes`: the defaults on a new Mac; on one that's set up its settings stay and what is missing is
    made again."""
    def go():
        run = begin(None)
        with _signals(run):
            if run.fresh:
                return _new(run, lambda: _defaults(run))
            suggest_nothing(run)
            kinds = _again(run)
            new_here = not os.path.isdir(run.state)              # settings brought along from another Mac
            S.make_state(run.state, S.resolve_tool("tmutil", run.env), _quietly)
            made.sweep_quietly(run.state, run.env, run.path)
            if new_here:
                whats_new.note_new_mac(run.env)
            return _report(run, put_up(run, not run.exact, kinds), KEPT)
    return _errors(go)


def _again(run):
    """What `setup --yes` does on a Mac that is set up, said before it does it: what it downloads, and which jobs it
    loads, which are the ones launchd lists now. One that somebody unloaded stays that way. Gives those kinds."""
    lines, get, size = [KEEPS], [], 0
    if not run.exact:
        plan_, why = S.models_plan(run.env)
        if why:
            raise S.SetupError(why)
        for m in plan_:
            if not m["present"]:
                n = (S.download_fact(m["key"], m["repo"], m["revision"]) or {}).get("bytes", 0)
                get.append("%s (%s)" % (m["key"], _gb(n) + " GB" if n else "its size isn't known"))
                size += n
        if S.venv_python(os.path.join(run.state, "venv", "bin", "python")) != S.VENV_PYTHON:
            get.append(PACKAGES_TOO)
            size += ENV_GB * 1e9
        free = _mac(run.env)["free"]
        if size and free is not None and free * 1e9 < size:
            raise S.SetupError(NO_DISK % (_gb(size), "%.1f" % free))
        lines.append(DOWNLOADS % _join(get) if get else NO_DOWNLOADS)
    prefix, launchctl = config.load(env=run.env).get("launchd.label_prefix"), S.resolve_tool("launchctl", run.env)
    kinds = [k for k in labels.KINDS if S.job_listing(launchctl, labels.label(k, prefix))[0]]
    out = [k for k in labels.KINDS if k not in kinds]
    if kinds:
        lines.append(LOADS % _join(JOB_WORDS[k] for k in kinds))
    if out:
        lines.append(STAY_OUT % (_join(JOB_WORDS[k] for k in out), "it" if len(out) == 1 else "them",
                                 "server" if out == ["server"] else "all"))
    print("\n".join(lines))
    sys.stdout.flush()
    return kinds


def suggest_nothing(run):
    """The profile's own folders, without counting anything."""
    from hayfind import estimate as E
    for f in E.indexed_folders(run.prof):
        run.rows.append(_row(run, config.expand(f if isinstance(f, str) else f["path"], run.env), True, True, True))
