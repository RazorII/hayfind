"""notify.py: tell the owner that something went wrong (a failed job, a stale index, missing weights), or send
a report, through the notifier the profile names (docs/contracts.md, part 4: notify).

    hayfind-run notify KIND SUBJECT [BODY]          (job_steps.sh, freshness_check.sh; BODY '-' reads stdin)
    notify.alert(kind, subject, body, attachments=[(name, bytes, "type/subtype")])

The profile's notify.backend picks the notifier (default macos):
  none     nothing is sent; the alert still goes to the event log, and counts as delivered
  log      one JSON line per alert in <state>/logs/alerts.jsonl (~/Library/Logs/hayfind/alerts.jsonl when the
           state folder is gone); attachments are saved under state/attachments/ and their paths logged
  macos    a macOS notification (osascript) and the same log line. A notification can't carry a file, so it
           shows each attachment's saved path instead
  smtp     a mail through the server the profile's notify.smtp names: host, port (465 for ssl, else 587),
           security ("starttls", the default, or "ssl"), from, to (one address or a list), user (default: from)
           and keychain_service. The password is the one login-Keychain item with that service name (and the
           user as its account), read when a mail goes out and at no other time; nothing else in the Keychain
           is looked at. With no keychain_service the server is used without logging in
  <name>   a plug-in: a module in one of the profile's plugin_paths (loaded with registry.load_plugin_modules)
           that declares NOTIFY_BACKEND = NotifyBackend(...) or NOTIFY_BACKENDS = [...]. Its
           send(subject, body, attachments, settings) returns "sent" or "not sent: <why>"; settings is the
           profile's notify.<name> object, and subject_prefix (when set) the prefix its subjects get unless the
           profile names one. A plug-in can't take a built-in backend's name

Whatever the backend, alert() answers in the words callers have always counted on: "sent" once the backend has
done its job (for log the line is written, for none there was nothing to do; the event log names the backend),
"dry run", "debounced" or "not sent: <why>". A backend that answers anything else is reported as not sent (an
answer that starts "dry run", a backend's own dry mode, passes through).

The subject gets a prefix: the profile's notify.subject_prefix when it sets one, else the backend's own
subject_prefix, else "hayfind: ". So a caller's subject never names the product, which the prefix names once
(collect's subjects name their step: "collect couldn't find file"). An alert never carries private text: callers pass
the step, exit codes, counts and log paths only. Every alert signature (kind + subject) goes out at most once per 24
hours (state/alerts.json).
With HAYFIND_DRY_MAIL=1 (every test) no backend sends anything: the alert is appended to alerts-dry.jsonl instead.
Under HAYFIND_FAKE_MODELS=1 the Mac's own tools run only as stand-ins (_HAYFIND_OSASCRIPT, _HAYFIND_SECURITY;
/usr/bin/false when unnamed), and smtp talks to a loopback host only.

stdlib only; runs on /usr/bin/python3 3.9.6.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from hayfind import statefolder as SF

HERE = Path(__file__).resolve().parent
DEBOUNCE_S = 24 * 3600
MAX_BODY = 2000
LOG_HINT = "Logs: ~/.hayfind/logs/ (job-<date>.log, events-<month>.jsonl) and ~/Library/Logs/hayfind/"

API_VERSIONS = (1,)
DEFAULT_BACKEND = "macos"                  # the profile's default (docs/contracts.md 4.1)
DEFAULT_PREFIX = "hayfind: "
NAME_RE = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")       # a backend's name, as the profile's notify.backend takes it
NOTE_TITLE_MAX = 120                       # what a notification shows of the subject
NOTE_TEXT_MAX = 240                        # and of the body (the whole alert is in the log)
SMTP_TIMEOUT = 30


def _home():
    return Path(os.environ.get("HAYFIND_HOME") or "~/.hayfind").expanduser()


def _state_dir():
    """state/ when the state folder exists; else ~/Library/Logs/hayfind, so an alert that the state
    folder is gone still debounces (and never recreates ~/.hayfind without its Time Machine exclusion). The same
    when state/ can't be made or set to 0700, the state folder gone since the look included."""
    h = _home()
    if h.is_dir():
        try:
            return SF.make(h / "state", h)
        except OSError:                                  # statefolder.Missing among them: the logs folder below
            pass
    d = Path.home() / "Library" / "Logs" / "hayfind"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def _read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _write(path, data):
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(str(tmp), str(path))


def _event(**fields):
    try:
        from hayfind import common
        common.log_event("alert", **fields)
    except Exception:                                   # a missing or broken common never stops an alert
        pass

# ------------------------------------------------------------------ the backends


@dataclass(frozen=True)
class NotifyBackend:
    """One notifier. send(subject, body, attachments, settings) returns "sent" (its job is done) or
    "not sent: <why>"; it may raise, and the alert then reports "not sent: <the error>". attachments is a list of
    (name, bytes, "type/subtype"), optionally with a fourth item, a path where the file already is. settings is
    the profile's notify.<name> object ({} when the profile has none). subject_prefix, when set, is the
    prefix this backend's subjects get unless the profile names one."""
    name: str
    send: Callable
    subject_prefix: Optional[str] = None
    api: int = 1


def _tool(real, var):
    """The Mac tool to run: `real`, except under fake models, where only the stand-in named by `var` runs, by the
    absolute path it resolves to (a bare name through PATH), and /usr/bin/false when it is unnamed, resolves to
    nothing absolute, or is the real tool (by path, a link or a hard link)."""
    if os.environ.get("HAYFIND_FAKE_MODELS") != "1":
        return real
    exe = os.environ.get(var) or "/usr/bin/false"
    if not os.path.isabs(exe):
        exe = shutil.which(exe) if os.sep not in exe else None
        if not exe or not os.path.isabs(exe):
            return "/usr/bin/false"
    try:
        if os.path.realpath(exe) == os.path.realpath(real) or os.path.samefile(exe, real):
            return "/usr/bin/false"
    except OSError:
        pass
    return exe


def _att_parts(a):
    """(name, data, mime, path or None) of one attachment."""
    name, data = str(a[0]), a[1] if isinstance(a[1], (bytes, bytearray)) else b""
    mime = str(a[2]) if len(a) > 2 and a[2] else "application/octet-stream"
    path = str(a[3]) if len(a) > 3 and a[3] else None
    return name, bytes(data), mime, path


def _log_file():
    """<state>/logs/alerts.jsonl; ~/Library/Logs/hayfind/alerts.jsonl when the state folder is gone, or logs/ can't
    be made or set to 0700 (the state folder gone since the look included)."""
    h = _home()
    if h.is_dir():
        try:
            return SF.make(h / "logs", h) / "alerts.jsonl"
        except OSError:                                  # statefolder.Missing among them: the logs folder below
            pass
    d = Path.home() / "Library" / "Logs" / "hayfind"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d / "alerts.jsonl"


def save_attachments(attachments):
    """Each attachment as a file, for a backend that can only show where a file is: one given with a path that
    exists stays where it is; the rest are written under state/attachments/ (0600, never over another file).
    Returns the paths, in order."""
    paths = []
    folder = None
    for a in attachments or ():
        name, data, _, path = _att_parts(a)
        if path and os.path.isfile(path):
            paths.append(path)
            continue
        if folder is None:
            folder = SF.make(_state_dir() / "attachments", _home())
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(name)).lstrip(".") or "attachment"
        stem, ext = os.path.splitext(safe)
        p, n = folder / safe, 1
        while True:
            try:
                fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                break
            except FileExistsError:
                n += 1
                p = folder / ("%s-%d%s" % (stem, n, ext))
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        paths.append(str(p))
    return paths


def log_alert(backend, subject, body, attachments, paths=()):
    """One JSON line in the alert log. Returns its path."""
    f = _log_file()
    atts = []
    for i, a in enumerate(attachments or ()):
        name, data, mime, _ = _att_parts(a)
        atts.append([name, len(data), mime, paths[i] if i < len(paths) else None])
    line = json.dumps({"at": time.time(), "backend": backend, "subject": subject, "body": body, "attachments": atts},
                      ensure_ascii=False)
    fd = os.open(str(f), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a") as fh:
        fh.write(line + "\n")
    return f


def _send_none(subject, body, attachments, settings):
    return "sent"                                        # nothing to do: the event log has the alert


def _send_log(subject, body, attachments, settings):
    log_alert("log", subject, body, attachments, save_attachments(attachments))
    return "sent"


def notification_text(subject, body, paths=()):
    """(title, text) of the notification: the subject, then each attachment's path in full, then as much of the
    body as fits."""
    title = " ".join(str(subject).split())[:NOTE_TITLE_MAX]
    if title.startswith("-"):                            # never read as an option by osascript
        title = " " + title
    lines = ["Attached: %s" % p for p in paths]
    rest = " ".join(str(body).split())
    if len(rest) > NOTE_TEXT_MAX:
        rest = rest[:NOTE_TEXT_MAX - 1] + "…"
    return title, "\n".join(lines + ([rest] if rest else []))


def _send_macos(subject, body, attachments, settings):
    paths = save_attachments(attachments)
    logged = log_alert("macos", subject, body, attachments, paths)
    title, text = notification_text(subject, body, paths)
    exe = _tool("/usr/bin/osascript", "_HAYFIND_OSASCRIPT")
    argv = [exe, "-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
            "-e", "end run", title, text]
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
        rc = r.returncode
    except (OSError, subprocess.SubprocessError) as e:
        return "not sent: the notification failed (%s); the alert is in %s" % (type(e).__name__, logged)
    if rc != 0:
        return "not sent: the notification failed (exit %s); the alert is in %s" % (rc, logged)
    return "sent"


def keychain_password(service, account=None):
    """The password of the one login-Keychain item named by `service` (and `account`), read now; None when
    there is no such item. Nothing else in the Keychain is looked at, and the value is never logged."""
    exe = _tool("/usr/bin/security", "_HAYFIND_SECURITY")
    argv = [exe, "find-generic-password", "-s", service] + (["-a", account] if account else []) + ["-w"]
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    pw = r.stdout.decode("utf-8", "replace").rstrip("\n")
    return pw or None


def _loopback(host):
    """Whether `host` is this Mac by name or by a loopback address (127.0.0.0/8, ::1)."""
    import ipaddress
    h = str(host or "").strip("[]").lower().rstrip(".")
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def smtp_connect(host, port, security, timeout):
    """An open SMTP connection, TLS on (ssl from the start, or starttls). Under fake models only a loopback host."""
    import smtplib
    import ssl
    if os.environ.get("HAYFIND_FAKE_MODELS") == "1" and not _loopback(host):
        raise OSError("under fake models smtp talks to a loopback host only")
    ctx = ssl.create_default_context()
    if security == "ssl":
        return smtplib.SMTP_SSL(host, port, timeout=timeout, context=ctx)
    s = smtplib.SMTP(host, port, timeout=timeout)
    try:
        s.ehlo()
        s.starttls(context=ctx)
        s.ehlo()
    except BaseException:
        s.close()
        raise
    return s


def smtp_message(subject, body, attachments, settings):
    """The mail smtp would send, or a str saying what the settings lack."""
    import email.message
    import email.utils
    s = settings if isinstance(settings, dict) else {}
    sender = s.get("from")
    to = s.get("to")
    to = [to] if isinstance(to, str) else to
    if not isinstance(s.get("host"), str) or not s.get("host") or not isinstance(sender, str) or not sender \
            or not isinstance(to, list) or not to or not all(isinstance(x, str) and x for x in to):
        return "notify.smtp needs host, from and to"
    msg = email.message.EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(to)
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid()
    msg.set_content(body)
    for a in attachments or ():
        name, data, mime, _ = _att_parts(a)
        main, _, sub = mime.partition("/")
        msg.add_attachment(data, maintype=main or "application", subtype=sub or "octet-stream",
                           filename=os.path.basename(name) or "attachment")
    return msg


def _send_smtp(subject, body, attachments, settings):
    s = settings if isinstance(settings, dict) else {}
    security = s.get("security") or "starttls"
    if security not in ("starttls", "ssl"):
        return "not sent: notify.smtp.security must be starttls or ssl"
    port = s.get("port") or (465 if security == "ssl" else 587)
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
        return "not sent: notify.smtp.port must be a port number"
    msg = smtp_message(subject, body, attachments, s)
    if isinstance(msg, str):
        return "not sent: " + msg
    user = s.get("user") if isinstance(s.get("user"), str) and s.get("user") else s["from"]
    service = s.get("keychain_service")
    password = None
    if service:
        if not isinstance(service, str):
            return "not sent: notify.smtp.keychain_service must be a name"
        password = keychain_password(service, user)
        if password is None:
            return "not sent: no password in the Keychain item notify.smtp.keychain_service names"
    import smtplib
    try:
        conn = smtp_connect(s["host"], port, security, SMTP_TIMEOUT)
        try:
            if password is not None:
                conn.login(user, password)
            conn.send_message(msg)
        finally:
            try:
                conn.quit()
            except (OSError, smtplib.SMTPException):
                pass
    except (OSError, smtplib.SMTPException) as e:
        return "not sent: %s: %s" % (type(e).__name__, e)
    return "sent"


# Late-bound, so a test that replaces one of the functions above replaces what the backend runs.
BACKENDS = {b.name: b for b in (
    NotifyBackend("none", lambda *a: _send_none(*a)),
    NotifyBackend("log", lambda *a: _send_log(*a)),
    NotifyBackend("macos", lambda *a: _send_macos(*a)),
    NotifyBackend("smtp", lambda *a: _send_smtp(*a)),
)}


def backends_of(mod, origin="", problems=None):
    """The valid NotifyBackends a plug-in module declares (NOTIFY_BACKEND, or NOTIFY_BACKENDS); each invalid one
    is described in `problems`."""
    problems = problems if problems is not None else []
    found = []
    if hasattr(mod, "NOTIFY_BACKEND"):
        found.append(getattr(mod, "NOTIFY_BACKEND"))
    many = getattr(mod, "NOTIFY_BACKENDS", ())
    if isinstance(many, (list, tuple)):
        found.extend(many)
    else:
        problems.append("%s: NOTIFY_BACKENDS must be a list" % origin)
    out = []
    for b in found:
        name = getattr(b, "name", None)
        prefix = getattr(b, "subject_prefix", None)
        if not isinstance(name, str) or not NAME_RE.match(name):
            problems.append("%s: a notify backend needs a lowercase name" % origin)
        elif not callable(getattr(b, "send", None)):
            problems.append("%s: notify backend %s has no send()" % (origin, name))
        elif getattr(b, "api", 1) not in API_VERSIONS:
            problems.append("%s: notify backend %s wants api %r; this core speaks %s"
                            % (origin, name, getattr(b, "api", None), ", ".join(map(str, API_VERSIONS))))
        elif prefix is not None and not isinstance(prefix, str):
            problems.append("%s: notify backend %s: subject_prefix must be a string" % (origin, name))
        else:
            out.append(b)
    return out


def find_backend(name, plugin_paths=()):
    """(the NotifyBackend called `name` or None, problems): a built-in by name, else the one a plug-in in
    `plugin_paths` declares. A plug-in can't take a built-in name; of two plug-ins declaring one
    name, the first (in plugin_paths order, files by name) wins."""
    if name in BACKENDS:
        return BACKENDS[name], []
    problems = []
    found = None
    if plugin_paths:
        from hayfind import registry
        try:
            mods = registry.load_plugin_modules(list(plugin_paths), on_error=lambda e: problems.append(str(e)))
        except (TypeError, ValueError) as e:
            mods = []
            problems.append(str(e))
        for mod, origin in mods:
            for b in backends_of(mod, origin, problems):
                if b.name in BACKENDS:
                    problems.append("%s: refused: %s is a built-in notify backend" % (origin, b.name))
                elif b.name == name and found is None:
                    found = b
                elif b.name == name:
                    problems.append("%s: refused: a second notify backend called %s" % (origin, name))
    if found is None:
        problems.append("no notify backend called %s" % name)
    return found, problems


def settings_from(profile=None):
    """(what the profile says about notifying, a note). The profile is config.load()'s when none is given. One
    that can't be read (or a missing config module) gives the defaults, and the note says so: an alert must
    still go out."""
    try:
        if profile is None:
            from hayfind import config
            profile = config.load()
        backend = profile.get("notify.backend", None) or DEFAULT_BACKEND
        prefix = profile.get("notify.subject_prefix", None)
        conf = profile.get("notify", None)
        paths = profile.path_list("plugin_paths")
    except Exception as e:                               # noqa: BLE001: ProfileError, ImportError, a broken file
        what = getattr(e, "code", None) or type(e).__name__
        return ({"backend": DEFAULT_BACKEND, "prefix": None, "notify": {}, "plugin_paths": []},
                "(The profile couldn't be read (%s), so this went through the default notifier.)" % what)
    return ({"backend": backend if isinstance(backend, str) else DEFAULT_BACKEND,
             "prefix": prefix if isinstance(prefix, str) else None,
             "notify": conf if isinstance(conf, dict) else {},
             "plugin_paths": list(paths)}, "")

# ------------------------------------------------------------------ one alert


def alert(kind, subject, body="", debounce_s=DEBOUNCE_S, attachments=None, profile=None, logs=True):
    """Send `subject` through the profile's notifier unless the same kind+subject went out within debounce_s.
    attachments: [(filename, bytes, "type/subtype")], e.g. the report's PDF. profile: a config.Profile to use
    instead of loading one. logs: end the body with where the logs are, as for everything that went wrong. Returns
    "sent" (the backend did its job), "dry run", "debounced" or "not sent: …", whatever the backend: the report's
    once-only mail and collect count on these words."""
    attachments = list(attachments or [])
    st, note = settings_from(profile)
    backend, problems = find_backend(st["backend"], st["plugin_paths"])
    if st["prefix"] is not None:
        prefix = st["prefix"]
    elif backend is not None and backend.subject_prefix is not None:
        prefix = backend.subject_prefix
    else:
        prefix = DEFAULT_PREFIX
    subject = "%s%s" % (prefix, " ".join(str(subject).split()))
    body = str(body or "").strip()
    if len(body) > MAX_BODY:
        body = body[:MAX_BODY] + "\n…"
    body = "\n\n".join(x for x in (body, "\n".join(x for x in (LOG_HINT if logs else "", note) if x)) if x)
    sig = hashlib.sha1(("%s\x00%s" % (kind, subject)).encode("utf-8")).hexdigest()[:16]
    sd = _state_dir()
    path = sd / "alerts.json"
    state = _read(path)
    now = time.time()
    last = state.get(sig, {}).get("sent_at", 0)
    if debounce_s and now - last < debounce_s:
        _event(alert_kind=kind, subject=subject, result="debounced", backend=st["backend"])
        return "debounced"
    if os.environ.get("HAYFIND_DRY_MAIL") == "1":
        fd = os.open(str(sd / "alerts-dry.jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps({"at": now, "kind": kind, "subject": subject, "body": body,
                                "attachments": [[a[0], len(a[1]), a[2]] for a in attachments]},
                               ensure_ascii=False) + "\n")
        result = "dry run"
    elif backend is None:
        try:
            logged = log_alert(st["backend"], subject, body, attachments, save_attachments(attachments))
            result = "not sent: %s (the alert is in %s)" % ("; ".join(problems), logged)
        except OSError as e:
            result = "not sent: %s; and the log failed: %s" % ("; ".join(problems), e)
    else:
        conf = st["notify"].get(backend.name)
        try:
            result = backend.send(subject, body, attachments, conf if isinstance(conf, dict) else {})
        except Exception as e:                          # noqa: BLE001 — report, never crash the caller
            result = "not sent: %s: %s" % (type(e).__name__, e)
        if not isinstance(result, str) or not (result == "sent" or result.startswith(("not sent", "dry run"))):
            result = "not sent: the %s backend answered %r" % (backend.name, result)
    if result in ("sent", "dry run"):
        state[sig] = {"kind": kind, "subject": subject, "sent_at": now}
        _write(path, state)
    _event(alert_kind=kind, subject=subject, result=result, backend=st["backend"])
    return result


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or argv[0] in ("-h", "--help"):
        print("usage: notify.py KIND SUBJECT [BODY]  (BODY '-' reads stdin)", file=sys.stderr)
        return 2
    body = argv[2] if len(argv) > 2 else ""
    if body == "-":
        body = sys.stdin.read()
    res = alert(argv[0], argv[1], body)
    print(res)
    return 1 if res.startswith("not sent") else 0


if __name__ == "__main__":
    sys.exit(main())
