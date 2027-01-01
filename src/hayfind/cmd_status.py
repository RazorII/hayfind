"""cmd_status.py: the status command (split from cli.py).

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path

from hayfind import common as C
from hayfind.cli import EXIT_OK, json_text, term_text
from hayfind import cmd_search

def _selection():
    """The models the profile selects (tiers.current: the space searches use and its folder, a new one being
    built beside it, the challenger, the reranker, the tier); None when it can't be worked out here."""
    try:
        from hayfind import tiers
        return tiers.current()
    except Exception:                                # noqa: BLE001 — status still answers without it
        return None


def _reranker_state(sel):
    """What the selection does with the reranker: on, off (the tier has one and the profile turned it off) or
    none (cmd_tier.reranker_state); None when there is no selection to tell."""
    if not sel:
        return None
    try:
        from hayfind import cmd_tier
        return cmd_tier.reranker_state(sel)["state"]
    except Exception:                                # noqa: BLE001 — status still answers without it
        return None


def _reranker_words(md):
    """The models line's reranker part (cmd_tier.reranker_words), or None."""
    try:
        from hayfind import cmd_tier
        return cmd_tier.reranker_words(cmd_tier.reranker_state(md))
    except Exception:                                # noqa: BLE001
        return None


SELECTION = _selection()
MAIN_KEY, CHALLENGER_KEY = ((SELECTION or {}).get("main"), (SELECTION or {}).get("challenger"))   # models.MAIN, CHALLENGER
NEXT_KEY = (SELECTION or {}).get("next")             # models.NEXT: built beside MAIN, its successor at full coverage

# ------------------------------------------------------------------ status

def _vec_folder(key):
    try:
        from hayfind import models
        return Path(models.vec_folder(key))
    except Exception:                                # noqa: BLE001 — venv-only or missing: newest folder for the key
        hits = sorted(C.P.vec_dir.glob(key + "-*"), key=lambda p: p.stat().st_mtime) if C.P.vec_dir.is_dir() else []
        return hits[-1] if hits else None


_ORIGIN_KINDS = {"builtin": "built-in", "entry_point": "entry point", "plugin": "plug-in"}


def _readers():
    """The installed readers (name, where each came from, what it needs) and the ones the registry refused;
    `off` lists the installed readers the profile switches off (its `sources` switches), `missing` the sources
    a switch turns on that no installed reader serves. `off_not_installed`, only when there is one: the sources
    a switch turns off whose reader isn't installed, hidden from searches all the same."""
    from hayfind import sources as S
    try:
        reg = S.registry()
    except Exception as e:                           # noqa: BLE001 — a profile that can't be read, say
        return {"installed": [], "refused": [], "error": "%s: %s" % (type(e).__name__, e)}
    try:
        switches, off = S.switch_state(), S.off_sources()
    except Exception:                                # noqa: BLE001 — no switches to read: every reader is on
        switches, off = {}, ()
    out = {"installed": [{"name": n, "origin": reg.origin(n), "permissions": list(reg.get(n).permissions)}
                         for n in reg.names()],
           "refused": [str(e) for e in reg.refused],
           "off": sorted(n for n, v in switches.items() if v == "off"),
           "missing": sorted(n for n, v in switches.items() if v == "missing")}
    gone = sorted(n for n in off if n not in reg)
    if gone:
        out["off_not_installed"] = gone
    return out


# Runs are ordered by the instant they started, not by their text: a started time carries the zone it was
# written in, and two zones' texts don't sort as their instants do. rowid breaks a tie (it is insert order).
_NEWEST = " ORDER BY julianday(started) DESC, rowid DESC LIMIT 1"


def _instant(text):
    """A started time as an aware datetime (its own offset), else None."""
    from datetime import datetime
    try:
        d = datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo is not None else None


def _not_later(a, b):
    """True when time a is at or before time b, comparing instants (text only when either can't be read)."""
    ia, ib = _instant(a), _instant(b)
    if ia is None or ib is None:
        return str(a) <= str(b)
    return ia <= ib


def _schedule():
    """What the index job does or waits for (when.now), its schedule and what waits; None when it can't be told."""
    try:
        from hayfind import when
        k = when.look()
        return dict(when.now(k), lines=when.lines(k), waiting=k["tick"]["waiting"],
                    schedule={n: k["sched"].get(n) for n in ("big", "new", "night", "quiet_hours", "why")})
    except Exception:                                # noqa: BLE001 — status still answers without it
        return None


def gather_status(scan=True, server=True):
    """What `status --json` shows. server=False leaves out the server block (its "server" stays {}): the server's
    own status op calls it so, since that block asks the server for its status, which the server can't answer
    while it is answering this."""
    st = {"home": str(C.HOME), "index": None, "runs": {}, "redactions": {}, "pages": {}, "vectors": {},
          "server": {}, "gpu": None, "log": None}
    st["readers"] = _readers()
    if C.P.index_db.exists():
        db = C.open_index(readonly=True)
        try:
            from hayfind import members, schema
            version = schema.version(db)
            per = {}
            for src, state, n in db.execute("SELECT source, state, COUNT(*) FROM documents GROUP BY source, state"):
                per.setdefault(src, {})[state] = n
            st["index"] = {"documents": per, "chunks": db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],
                           "index_gen": C.meta_get(db, "index_gen"), "size_mb": round(C.P.index_db.stat().st_size / 1e6, 1)}
            st["index"]["not_installed"] = _not_installed(set(per) | set(_recorded(db)))
            with contextlib.suppress(sqlite3.Error):     # an index no run has opened yet has no such table
                inside = members.counted(db)[1]
                if inside:
                    st["index"]["in_archives"] = inside
                    st["index"]["files"] = dict(db.execute("SELECT state, COUNT(*) FROM documents WHERE source='file' "
                                                           "AND instr(doc_id, '//')=0 GROUP BY state"))
            hidden = _hidden_pages(db)
            if hidden:
                st["index"]["hidden_pages"] = hidden
            st["index"]["schema_version"] = version
            st["index"]["needs_migrate"] = bool(version) and version < schema.VERSION
            # A collect that read protected sources probes their access (access.<source>); the hourly job's
            # `collect --source page` that follows it doesn't. Status shows the newest probing run as `collect`,
            # since that is where access problems and eviction counts show, and a newer page-only run beside it
            # as `collect_pages` (the page-only run hid them every hour).
            picks = [(kind, kind, "") for kind in C.STAT_KEYS]
            picks[[k for k, _, _ in picks].index("collect")] = ("collect", "collect", " AND stats LIKE '%\"access.%'")
            picks.append(("collect_pages", "collect", " AND stats NOT LIKE '%\"access.%'"))
            for name, kind, cond in picks:
                r = db.execute("SELECT run_id, started, ended, ok, stats FROM runs WHERE kind=?%s%s" % (cond, _NEWEST),
                               (kind,)).fetchone()
                if name == "collect" and not r:          # only page-only runs so far: show the newest of those
                    r = db.execute("SELECT run_id, started, ended, ok, stats FROM runs WHERE kind=?" + _NEWEST,
                                   (kind,)).fetchone()
                if not r or (name == "collect_pages" and "collect" in st["runs"]
                             and _not_later(r[1], st["runs"]["collect"]["started"])):
                    continue
                try:
                    raw = json.loads(r[4] or "{}")
                except ValueError:
                    raw = {}
                keys = set(C.STAT_KEYS[kind]) | (set(_reader_stat_keys()) if kind == "collect" else set())
                stats = {k: raw[k] for k in raw if k in keys or k.startswith(C.STAT_PREFIXES)}
                last_bad = None
                if name != "collect_pages":
                    last_bad = db.execute("SELECT run_id, started FROM runs WHERE kind=? AND ok=0" + _NEWEST,
                                          (kind,)).fetchone()
                st["runs"][name] = {"run_id": r[0], "started": r[1], "ended": r[2], "ok": r[3], "stats": stats,
                                    "last_failed": list(last_bad) if last_bad else None}
            tot = {}
            for (s,) in db.execute("SELECT stats FROM runs WHERE kind='collect'"):
                try:
                    raw = json.loads(s or "{}")
                except ValueError:
                    continue
                for k, v in raw.items():
                    if k.startswith("redactions.") and isinstance(v, (int, float)):
                        rule = k.split(".", 1)[1]
                        tot[rule] = tot.get(rule, 0) + v
            st["redactions"] = tot
            st["pages"] = dict(db.execute("SELECT status, COUNT(*) FROM pages GROUP BY status").fetchall())
            n_chunks = st["index"]["chunks"]
        finally:
            db.close()
    else:
        n_chunks = 0
    sel = SELECTION or {}
    st["models"] = {k: sel.get(k) for k in ("tier", "tier_name", "exact_only", "main", "main_from", "next",
                                            "challenger", "reranker", "dtype")}
    st["models"]["reranker_state"] = _reranker_state(sel)
    roles = [("main", MAIN_KEY), ("challenger", CHALLENGER_KEY)] + ([("next", NEXT_KEY)] if NEXT_KEY else [])
    for role, key in roles:
        # A space searches use whose lock isn't its row's today (recorded in another dtype, or before the row
        # changed) has its own folder; every other role's is the row's (_vec_folder).
        own = sel.get("main_folder") if role == "main" and sel.get("main_lock") is not None else None
        f = (C.P.vec_dir / own) if own else (_vec_folder(key) if key else None)
        cov = None
        if f is not None and (f / "coverage.json").is_file():
            try:
                cov = json.loads((f / "coverage.json").read_text())
            except ValueError:
                cov = None
        if cov is not None:
            covered, missing = cov.get("covered") or 0, cov.get("missing") or 0
            so_far = cov.pop("order", None)              # for _gather_progress
            if role == "main" and server:
                _gather_progress(st, dict(cov, order=so_far))
            cov["pct"] = round(100.0 * covered / (covered + missing), 1) if covered + missing else None
            # The file is written at the index_gen embed saw; collect moves the index on after that. A coverage
            # counted at another gen says nothing about the chunks gained since, so estimate the gap and say so.
            try:
                gens = int(cov["index_gen"]), int((st["index"] or {})["index_gen"])
            except (KeyError, TypeError, ValueError, OverflowError):     # OverflowError: json.loads reads Infinity
                gens = None
            if gens is not None and gens[0] != gens[1]:
                n = min(n_chunks, max(missing, n_chunks - covered))
                cov["estimated_missing"] = n
                cov["pct"] = round(100.0 * (n_chunks - n) / n_chunks, 1) if n_chunks else None
        st["vectors"][role] = {"key": key, "folder": f.name if f else None, "coverage": cov}
    if server:
        st["schedule"] = _schedule()
        _gather_folders(st, scan)
        _gather_files(st, scan)
        from hayfind import client
        st["server"]["launchd"] = client.agent_info() if client.is_real_home() else None
        st["server"]["direct_socket"] = C.P.sock_direct.exists()
        if C.P.sock_direct.exists():
            try:
                st["server"]["direct"] = client.request("status", timeout_s=5, spawn=False)
            except Exception as e:                   # noqa: BLE001
                st["server"]["direct"] = {"ok": False, "error": str(e)}
    st["gpu"] = cmd_search.gpu_holder()
    if C.P.log_db.exists():
        try:
            st["log"] = _gather_log()
        except (sqlite3.Error, RuntimeError, OSError) as e:      # damaged, busy, or a newer version's
            st.setdefault("warnings", []).append(LOG_UNREAD % e)
    if st["index"] and st["index"].get("needs_migrate"):
        st.setdefault("warnings", []).append("the index is schema version %s and this code writes version %s: run "
                                             "`hayfind migrate` before the next collect"
                                             % (st["index"]["schema_version"], _schema_version()))
    for role in ("main",):
        cov = (st["vectors"][role] or {}).get("coverage")
        if cov and n_chunks and cov.get("pct") is not None and cov["pct"] < 95:
            st.setdefault("warnings", []).append("MAIN vectors cover only %s%% of chunks" % cov["pct"])
    for w in list(sel.get("problems") or []) + list(sel.get("warnings") or []):
        st.setdefault("warnings", []).append("models: %s" % w)
    for w in _misspelt_switches():
        st.setdefault("warnings", []).append(w)
    _gather_hooks(st, scan)
    return st


LOG_UNREAD = "the search log can't be read (%s), so its counts are missing here"


def _gather_log():
    """The search log's counts, for status."""
    from hayfind import searchlog
    db = searchlog.open_log(readonly=True)
    try:
        n = db.execute("SELECT COUNT(*) FROM searches").fetchone()[0]
        marked = db.execute("SELECT COUNT(DISTINCT search_id) FROM outcomes WHERE inferred=0").fetchone()[0]
        inferred = db.execute("SELECT COUNT(*) FROM outcomes WHERE inferred=1").fetchone()[0]
        found = len(searchlog.found_searches(modes=("full", "fast", "exact"), db=db))
        pending = db.execute("SELECT COUNT(*) FROM searches s WHERE NOT EXISTS (SELECT 1 FROM outcomes o "
                             "WHERE o.search_id=s.search_id)").fetchone()[0]
        return {"searches": n, "marked": marked, "found": found, "pending": pending, "inferred_rewords": inferred,
                "by_initiator": dict(db.execute("SELECT initiator, COUNT(*) FROM searches GROUP BY initiator"))}
    finally:
        db.close()


def _gather_progress(st, cov):
    """by_meaning: what search by meaning is ready for while many texts wait (order.progress). It may name a folder of
    order.first, so it isn't in what the server answers either."""
    from hayfind import config, order
    from hayfind import sources as S
    try:
        prof = config.load()
        said = order.progress(cov, st["index"]["index_gen"], prof.get("order.first"), S.off_sources(prof))
    except Exception:                                # noqa: BLE001 — status still answers without it
        return
    if said:
        st["by_meaning"] = said


def _gather_folders(st, scan):
    """The folders whose drive doesn't answer, the left-out ones that aren't there any more, and what the next index run
    removes or holds back and whether a clean-up is due (seconds for a big index, so not with --no-scan), and how many
    documents wait for a secret scan. Paths, so not in what the server answers."""
    from hayfind import config
    from hayfind import overview as O
    try:
        r, there = O.looked(config.load())
        silent, gone = O.no_answer(there), O.left_out_gone(r, there)
        said = O.to_be_removed(there is None) if scan else None
        held = O.held_back() if said == "waiting" else {}
        due, left = O.clean_up_due(), O.scan_left()
    except Exception:                                # noqa: BLE001 — status still answers without them
        return
    if silent:
        st["no_answer"] = silent
    if gone:
        st["left_out_gone"] = gone
    if said is not None:
        st["to_be_removed"] = said
    if held:
        st["held_back"] = held
    if due:
        st["clean_up_due"] = True
    if left:
        st["scan_left"] = left


def _gather_files(st, scan):
    """files: how many files of each kind are searchable, and what became of the others (file_counts.gather);
    unwalled: the programs that read files without the wall, when there are any. It goes
    through every file in the index, so not with --no-scan."""
    from hayfind import file_counts
    if not scan or not st["index"]:
        return
    try:
        db = C.open_index(readonly=True)
        try:
            st["files"] = file_counts.gather(db)
            bare = file_counts.unwalled(db)
            if bare:
                st["unwalled"] = bare
        finally:
            db.close()
    except Exception:                                # noqa: BLE001 — status still answers without it
        return


def _status_hooks():
    """(the status hooks the profile's plug-in folders declare, problems): hooks.collect("status", …)."""
    from hayfind import hooks
    from hayfind import sources as S
    try:
        paths = S.plugin_paths()
    except Exception as e:                           # noqa: BLE001 — a profile that can't be read: no hooks
        return [], ["the profile can't be read for its plug-in folders: %s: %s" % (type(e).__name__, e)]
    return hooks.collect("status", paths)


# The keys status sets only when there is something to say, two of them after the hooks have run: never a hook's, even
# while st doesn't hold them yet.
HOOK_RESERVED = ("warnings", "hook_problems", "no_answer", "left_out_gone", "to_be_removed", "held_back",
                 "clean_up_due", "scan_left", "by_meaning", "files", "unwalled")


def _gather_hooks(st, scan):
    """Each status hook's keys into st (its gather(scan)); a key st already holds, or one of HOOK_RESERVED, is
    refused, and a hook that fails or answers something other than a dict is named under hook_problems and in a
    warning."""
    found, problems = _status_hooks()
    for h in found:
        try:
            got = h.gather(scan)
        except Exception as e:                       # noqa: BLE001 — a plug-in's own failure never stops status
            problems.append("status hook %s failed: %s: %s" % (h.name, type(e).__name__, str(e)[:200]))
            continue
        if not isinstance(got, dict):
            problems.append("status hook %s answered %s, not a dict" % (h.name, type(got).__name__))
            continue
        for k, v in got.items():
            if not isinstance(k, str) or k in st or k in HOOK_RESERVED:
                problems.append("status hook %s: refused the key %r (taken, or not a name)" % (h.name, k))
                continue
            st[k] = v
    if problems:
        st["hook_problems"] = problems
        warnings = st.get("warnings")
        st["warnings"] = (list(warnings) if isinstance(warnings, list) else []) + ["plug-in: %s" % p for p in problems]


def _render_hooks(st):
    """The lines each status hook's render(st) prints; a hook that fails prints nothing (gather named it)."""
    out = []
    for h in _status_hooks()[0]:
        if h.render is None:
            continue
        try:
            lines = h.render(st)
        except Exception:                            # noqa: BLE001
            continue
        if isinstance(lines, str):
            lines = [lines]                          # one line, never one per character
        if isinstance(lines, (list, tuple)):
            out += [str(x) for x in lines]
    return out


def _schema_version():
    from hayfind import schema
    return schema.VERSION


def _not_installed(names):
    """The sources the index holds (or has recorded) whose reader isn't installed: their documents stay
    searchable, and status names them."""
    from hayfind import sources as S
    try:
        return S.not_installed(names)
    except Exception:                                # noqa: BLE001 — no registry here: say nothing rather than guess
        return []


def _hidden_pages(db):
    """How many pages in the index no search finds because only documents of an app that's off link to them."""
    from hayfind import sources as S
    try:
        return len(S.hidden_pages(db, S.off_sources()))
    except Exception:                                # noqa: BLE001 — no switches to read: _readers says so
        return 0


def _misspelt_switches():
    """The profile's switches no reader could answer to (`CHATS`, say), which switch nothing, in the words of the
    profile's own warnings, as doctor shows them."""
    from hayfind import config
    try:
        return [w for w in config.load().warnings if w.startswith("unknown key sources.")]
    except Exception:                                # noqa: BLE001 — _readers says that it can't be read
        return []


def _recorded(db):
    from hayfind import sources as S
    return S.known(db)


def _reader_stat_keys():
    from hayfind import sources as S
    try:
        return S.stat_keys()
    except Exception:                                # noqa: BLE001
        return ()


def _listing(ix):
    """The sources status lists, in listing order: the installed ones, then those whose reader is gone."""
    from hayfind import sources as S
    gone = list(ix.get("not_installed") or [])
    try:
        have = S.names()
    except Exception:                                # noqa: BLE001
        have = []
    return have + [s for s in sorted(ix["documents"]) if s not in have and s not in gone] + gone


def _coverage_words(st, cov):
    if "estimated_missing" not in cov:
        return "%s%% of chunks (%s missing)" % (cov.get("pct"), cov.get("missing"))
    return "%s%% of chunks (about %s missing; last counted at gen %s, the index is at gen %s)" % (
        cov.get("pct"), cov["estimated_missing"], int(cov["index_gen"]), int(st["index"]["index_gen"]))


HIDDEN_PAGES = "   (%d hidden while chats are off)"


def render_status(st):
    from hayfind import overview as O
    out = ["hayfind status · %s" % st["home"]]
    if st.get("schedule"):
        out.append("now: %s" % st["schedule"]["text"])
    ix = st["index"]
    rd = st.get("readers") or {}
    rd_off = set(rd.get("off") or []) | set(rd.get("off_not_installed") or [])
    if not ix:
        out.append("index: none yet (run collect)")
    else:
        out.append("index: %d chunks · gen %s · %.1f MB" % (ix["chunks"], ix["index_gen"], ix["size_mb"]))
        if ix.get("needs_migrate"):
            out.append("index: schema version %s, which this code can't write: run `hayfind migrate`"
                       % ix.get("schema_version"))
        gone = set(ix.get("not_installed") or [])
        for src in _listing(ix):
            states = ix["documents"].get(src, {})
            if states:
                told = ix.get("files") or states if src == "file" else states
                out.append("  %-9s %s%s" % (src, " · ".join("%s %d" % (k, v) for k, v in sorted(told.items())),
                                            O.off_words(src, sum(states.values())) if src in rd_off else
                                            "   (reader not installed: still searchable)" if src in gone else
                                            HIDDEN_PAGES % ix["hidden_pages"]
                                            if src == "page" and ix.get("hidden_pages") else
                                            "   (with %s)" % O.in_archives(ix["in_archives"])
                                            if src == "file" and ix.get("in_archives") else ""))
            elif src in gone:
                out.append("  %-9s none left   (reader not installed)" % src)
            elif src in rd_off:
                out.append("  %-9s%s" % (src, O.off_words(src, 0)))
    if st.get("files"):
        from hayfind import file_counts
        out += file_counts.lines(st["files"])
    if st.get("unwalled"):
        from hayfind import file_counts
        out += file_counts.unwalled_lines(st["unwalled"])
    if st.get("held_back"):                          # what the next run of the index job doesn't take either
        out += O.held_words(st["held_back"])
    elif st.get("to_be_removed"):
        out.append("to be removed: %s" % O.TO_BE_REMOVED[st["to_be_removed"]])
    if st.get("clean_up_due"):
        out.append(O.CLEAN_UP_DUE)
    if st.get("scan_left"):
        out.append(O.scan_left_words(st["scan_left"]))
    if st.get("no_answer"):
        from hayfind.profile_store import NO_ANSWER
        out += [NO_ANSWER % O.shown(p) for p in st["no_answer"]]
    if st.get("left_out_gone"):
        out.append(O.gone_words(st["left_out_gone"]))
    if rd.get("installed"):
        out.append("readers:")
        for r in rd["installed"]:
            kind = str(r.get("origin") or "").split(":", 1)[0]
            out.append("  %-9s %s%s%s" % (r["name"], _ORIGIN_KINDS.get(kind, kind or "?"),
                                          " · needs " + ", ".join(r["permissions"]) if r.get("permissions") else "",
                                          " · off" if r["name"] in rd_off else ""))
    if rd.get("off"):
        out.append(O.OFF_LINE + ", ".join(O.app_name(n) for n in rd["off"]))
    if rd.get("missing"):
        out.append("switched on but no reader installed: " + ", ".join(rd["missing"]))
    for e in rd.get("refused") or []:
        out.append("reader refused: %s" % e)
    if rd.get("error"):
        out.append("readers: %s" % rd["error"])
    for kind, r in st["runs"].items():
        s = r["stats"]
        out.append("last %s: %s → %s · %s" % ("collect (pages only)" if kind == "collect_pages" else kind,
                                             r["started"], r["ended"] or "running?",
                                             "ok" if r["ok"] == 1 else "FAILED" if r["ok"] == 0 else "?"))
        if kind == "collect":
            acc = {k.split(".", 1)[1]: v for k, v in s.items() if k.startswith("access.")}
            if acc:
                out.append("  access: " + ", ".join("%s %s" % kv for kv in sorted(acc.items())))
            out.append("  evicted skipped %s · evicted dirs %s · unlisted dirs %s · refused %s · errors %s"
                       % tuple(s.get(k, 0) for k in ("evicted_skipped", "evicted_dirs", "unlisted_dirs", "refused", "errors")))
        else:
            out.append("  " + ", ".join("%s %s" % (k, v) for k, v in sorted(s.items()) if not k.startswith(C.STAT_PREFIXES)))
        if r["last_failed"]:
            out.append("  last failure: %s at %s" % tuple(r["last_failed"]))
    if st["redactions"]:
        out.append("redactions per rule (all collect runs): " + ", ".join(
            "%s %d" % kv for kv in sorted(st["redactions"].items(), key=lambda x: -x[1])))
    if st["pages"]:
        out.append("pages: " + ", ".join("%s %d" % kv for kv in sorted(st["pages"].items())))
    md = st.get("models") or {}
    if md.get("tier_name"):
        words = None if md.get("exact_only") else _reranker_words(md)
        out.append("models: tier %s (%s)%s%s" % (md["tier"], md["tier_name"], " · exact search only" if md.get("exact_only")
                                                  else " · %s" % md.get("dtype"), " · %s" % words if words else ""))
    for role, v in st["vectors"].items():
        cov = v.get("coverage")
        if not v["key"]:
            out.append("vectors %s: none (%s)" % (role, "exact search only" if role == "main" else "none configured"))
            continue
        out.append("vectors %s (%s): %s%s" % (role, v["folder"] or v["key"],
                                              _coverage_words(st, cov) if cov else "none yet",
                                              "; becomes main once complete" if role == "next" else ""))
    if st.get("by_meaning"):
        from hayfind import order
        out.append("search by meaning: " + order.words(st["by_meaning"], O.shown))
    srv = st["server"]
    if srv.get("launchd"):
        out.append("server: launchd agent loaded, %s%s" % (srv["launchd"].get("state") or "?",
                                                         " pid %s" % srv["launchd"]["pid"] if srv["launchd"].get("pid") else ""))
    elif srv.get("launchd") is None and st["home"] == str(Path.home() / ".hayfind"):
        out.append("server: launchd agent not loaded")
    if srv.get("direct_socket"):
        d = srv.get("direct") or {}
        out.append("server: direct (not under launchd: caller's priority) %s" % ("answering" if d.get("ok") else d.get("error", "")))
    g = st["gpu"]
    out.append("GPU: %s" % ("held by %s (pid %s, since %s)" % (g.get("role"), g.get("pid"), g.get("started")) if g else "free"))
    if st["log"]:
        lg = st["log"]
        out.append("log: %d searches · %d marked · %d found · %d pending · %d inferred rewords"
                   % (lg["searches"], lg["marked"], lg["found"], lg["pending"], lg["inferred_rewords"]))
    out += _render_hooks(st)
    for w in st.get("warnings", []):
        out.append("WARNING: " + w)
    return "\n".join(out)


def _file_names(a):
    """`status --files`: the names of the files that aren't searchable whole. No other command or answer has them."""
    from hayfind import file_counts
    from hayfind import overview as O
    if not C.P.index_db.exists():
        found = {}
    else:
        db = C.open_index(readonly=True)
        try:
            found = file_counts.names(db)
        finally:
            db.close()
    # term_text turns what json_text leaves, the characters that turn a line around, into escapes JSON reads back
    print(term_text(json_text(json.dumps(found, ensure_ascii=False, indent=1))) if a.json else
          "\n".join(file_counts.name_lines(found, O.held_words(O.held_back()))))
    return EXIT_OK


def cmd_status(a):
    if a.files:
        return _file_names(a)
    st = gather_status(scan=not a.no_scan)
    print(json.dumps(st, ensure_ascii=False, indent=1, default=str) if a.json else render_status(st))
    return EXIT_OK

# ------------------------------------------------------------------ the subcommand


def register(sub):
    s = sub.add_parser("status")
    s.add_argument("--json", action="store_true")
    s.add_argument("--files", action="store_true", help="the names of the files that aren't searchable whole, and why")
    s.add_argument("--no-scan", action="store_true", help="skip the plug-ins' slow status checks (their status hooks get scan=false)")
    return {"status": cmd_status}
