"""cmd_tier.py: the profile's tier and the models it runs.

    profile set-tier TIER|auto [--embedder KEY] [--dry-run] [--json]
    profile set-reranker on|off [--dry-run] [--json]
    models show [--json]
    models challenger-ready [--json]

set-tier writes a tier (0-3, exact, small, medium or large; auto: the tier for this Mac's memory) and its models
into the profile in use (HAYFIND_PROFILE, else ~/.config/hayfind/profile.json): models.embedder (the one
tiers.embedder_for gives the tier for this Mac's memory, as setup would, or --embedder, one of the others the
tier offers), models.reranker (the tier's), and drops a models.challenger that would equal the new embedder.
Every other key is kept as written. It never rebuilds a vector space in place
and never moves searches to an incomplete space: first it records the space searches use now (vec/main.json)
if nothing is recorded yet and that space holds vectors, at any coverage (models.keep_main), so searches keep
it while the embed job (`embed run --model next`) builds the new space in its own folder beside it; the new one
takes over only once it covers every chunk (models.settle). Only with no vectors anywhere is the new embedder's
space the one searches use from the start. --dry-run reports what the real run would do, the record it would
write included, and writes nothing. Exit 0 written (or shown, --dry-run), 2 usage (an unknown tier, an embedder
the tier doesn't offer), 3 the profile can't be written or wouldn't load.

set-reranker switches the tier's reranker: off writes models.reranker null, so a full search answers exactly
as a fast one does (as on a tier without a reranker: the reranker never loads, and no note says it was skipped);
on writes the tier's own reranker (tiers.json) back. It changes nothing else, builds nothing and records
nothing: the vector spaces stay as they are. On a tier without a reranker of its own (0 to 2), on is refused
with a message naming the tier; off there leaves a null models.reranker as it is. set-tier writes the tier's
own reranker again. While the reranker is off, replay doesn't score it and `hayfind report` leaves out its
"keep the reranker?" pair ("no reranker configured"). --dry-run and --json as for set-tier; exit 0 written
(or shown), 2 usage (on for a tier without a reranker), 3 the profile can't be written or wouldn't load.
reranker_state() says what a selection does with the reranker (on, off or none), for set-reranker, models
show, status and doctor.

models show prints what the profile selects: the tier, the space searches use, one being built beside it, the
challenger and the reranker, with their measured memory (or that the tier's reranker is off), and the tier
this Mac's memory would pick.

models challenger-ready exits 0 when the daily challenger step should run (the profile names a challenger and
its vector folder, for its current lock, already holds a vec.db: the first build is started by hand), else 1,
saying why; the scheduler calls it.

A profile whose tier is exact runs no embedder: the server answers its searches in exact mode at once, on
/usr/bin/python3 with no venv and no model (server.Server._search, client.server_python). When a profile on a
tier with an embedder is exact only (an unknown or null models.embedder, an unknown tier), the answer's notes
say why.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

from hayfind import common as C
from hayfind import config
from hayfind import tiers
from hayfind.cli import EXIT_OK, EXIT_NONE, EXIT_USAGE, die

EXIT_PROFILE = 3

# ------------------------------------------------------------------ profile set-tier


def profile_path(env=None):
    """(path, named): the profile file in use, as config.load finds it (HAYFIND_PROFILE, else the default)."""
    env = os.environ if env is None else env
    v = env.get(config.ENV_PROFILE)
    if v is not None:
        return Path(config.expand(v, env)), True
    return Path(config.expand(config.DEFAULT_PATH, env)), False


def _read_raw(path, named):
    """The profile file's own JSON object (not merged with the defaults); {} for a missing default file.
    config.ProfileError when it can't be read."""
    try:
        with open(str(path), encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        if named:
            raise config.ProfileError("unreadable", "%s doesn't exist" % path, path=str(path))
        return {}
    except (OSError, ValueError) as e:
        raise config.ProfileError("unreadable", "can't read %s: %s" % (path, e), path=str(path))
    if not isinstance(raw, dict):
        raise config.ProfileError("not_object", "%s isn't a JSON object" % path, path=str(path))
    return raw


def tier_changes(raw, tier, embedder=None):
    """(new profile object, changes): `raw` with the tier and its models written in. ValueError for an embedder
    the tier doesn't offer."""
    new = copy.deepcopy(raw)
    new.setdefault("contract", config.CONTRACT)
    new.setdefault("contract_version", config.CONTRACT_VERSION)
    changes = {}

    def put(obj, key, value, dotted):
        if obj.get(key) != value:                             # a missing key counts as null
            changes[dotted] = {"was": obj.get(key), "now": value}
        obj[key] = value

    put(new, "tier", tier["name"], "tier")
    if tier["tier"] == 0:
        if embedder:
            raise ValueError("the exact tier runs no embedder")
        return new, changes
    offered = [tier["embedder"]] + list(tier["embedder_options"] or [])
    emb = embedder or tier["embedder"]
    if emb not in offered:
        raise ValueError("tier %s offers %s, not %s" % (tier["name"], " or ".join(offered), emb))
    models = new.get("models") if isinstance(new.get("models"), dict) else {}
    new["models"] = models
    put(models, "embedder", emb, "models.embedder")
    put(models, "reranker", tier["reranker"], "models.reranker")
    if models.get("challenger") is not None and models.get("challenger") == emb:
        put(models, "challenger", None, "models.challenger")
    return new, changes


def _write(path, obj):
    """Writes the profile in one rename, keeping the file's mode (0600 for a new one) and following a link to
    the file it names."""
    real = Path(os.path.realpath(str(path)))
    real.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        mode = os.stat(str(real)).st_mode & 0o777
    except FileNotFoundError:
        mode = 0o600
    tmp = real.with_name(".%s.%d.tmp" % (real.name, os.getpid()))
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        os.write(fd, (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        os.fchmod(fd, mode)
    finally:
        os.close(fd)
    os.replace(str(tmp), str(real))


def set_tier(word, embedder=None, dry_run=False, env=None):
    """The work of `profile set-tier`, as a dict. Raises config.ProfileError when the profile can't be read or the
    result wouldn't load, ValueError for a tier or embedder that doesn't exist, OSError when the profile can't
    be written. Nothing is written with dry_run."""
    if str(word).strip().lower() == "auto":
        tier = tiers.pick(tiers.memsize_bytes())
    else:
        tier = tiers.tier_of(word)                            # with the embedder this Mac's memory gives it
        tier["embedder"], tier["embedder_options"] = tiers.embedder_for(tier["tier"], tiers.memsize_bytes())
    path, named = profile_path(env)
    raw = _read_raw(path, named)
    new, changes = tier_changes(raw, tier, embedder)
    text = json.dumps(new, indent=2, ensure_ascii=False) + "\n"
    prof = config.loads(text, source=str(path), env=env)      # refuses what wouldn't load, before anything changes
    out = {"ok": True, "profile": str(path), "tier": tier["tier"], "tier_name": tier["name"], "changes": changes,
           "dry_run": bool(dry_run), "pinned": None, "notes": []}
    if tier.get("why"):
        out["notes"].append(tier["why"])
    from hayfind import models as M
    record = tiers._READ
    if changes and dry_run:
        would = M.would_keep_main()                           # what the real run records first, without writing
        if would is not None:
            record = would
            out["notes"].append("would record the space searches use now (%s) first" % would["folder"])
    elif changes:
        out["pinned"] = M.keep_main()                         # "pinned": the space with vectors is now recorded
        _write(path, new)
    sel = tiers.select(prof, C.P.vec_dir, M.MODELS, M.RERANKERS, lock_of=M.lock_for, record=record)
    out["selection"] = {k: sel[k] for k in ("exact_only", "target", "dtype", "main", "main_from", "main_folder",
                                            "next", "next_folder", "challenger", "reranker")}
    out["warnings"] = sel["warnings"] + sel["problems"]
    if sel["next"]:
        out["notes"].append("searches keep %s (%s) until %s (%s) covers every chunk; the embed job builds it in its "
                            "own folder beside the old one" % (sel["main"], sel["main_folder"], sel["next"],
                                                               sel["next_folder"]))
    elif sel["main"] and sel["main_from"] == "profile" and changes.get("models.embedder"):
        out["notes"].append("no vector space holds vectors yet: %s's is the one searches use from the start"
                            % sel["main"])
    return out


def cmd_profile(a):
    if a.profile_cmd == "set-reranker":
        return cmd_set_reranker(a)
    if a.profile_cmd != "set-tier":
        return die(EXIT_USAGE, "profile: unknown subcommand %s" % a.profile_cmd)
    try:
        out = set_tier(a.tier, embedder=a.embedder, dry_run=a.dry_run)
    except config.ProfileError as e:
        return die(EXIT_PROFILE, "profile set-tier: %s" % e)
    except ValueError as e:
        return die(EXIT_USAGE, "profile set-tier: %s" % e)
    except OSError as e:
        return die(EXIT_PROFILE, "profile set-tier: can't write the profile: %s" % e)
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return EXIT_OK
    verb = "would set" if out["dry_run"] else "set"
    if not out["changes"]:
        print("profile %s: already tier %d (%s); nothing changed" % (out["profile"], out["tier"], out["tier_name"]))
    else:
        print("profile %s: %s tier %d (%s)" % (out["profile"], verb, out["tier"], out["tier_name"]))
        for k, v in sorted(out["changes"].items()):
            print("  %s: %s -> %s" % (k, json.dumps(v["was"]), json.dumps(v["now"])))
    if out["pinned"]:
        print("recorded the space searches use now: %s" % out["selection"]["main"])
    for n in out["notes"]:
        print("note: %s" % n)
    for w in out["warnings"]:
        print("warning: %s" % w)
    return EXIT_OK

# ------------------------------------------------------------------ profile set-reranker

RERANKER_WORDS = ("on", "off")


def reranker_state(sel):
    """What a selection (tiers.select's answer) does with the reranker, as a dict:

    state          "on": a full search reranks its top results with `reranker` (while its memory floor is
                   available); "off": the tier has a reranker of its own and the profile turned it off
                   (models.reranker null, or one this install doesn't know), so a full search answers as a fast
                   one does; "none": the tier runs no reranker, or the profile searches in exact mode only
    reranker       the reranker that runs (None unless on)
    tier_reranker  the tier's own (tiers.json; None on tiers 0 to 2)
    tier, tier_name
    """
    sel = sel or {}
    try:
        t = tiers.tier_of(sel["tier"] if sel.get("tier") is not None else tiers.DEFAULT_TIER)
    except ValueError:
        t = tiers.tier_of(0)
    rr, own = sel.get("reranker") or None, t["reranker"]
    state = "on" if rr else ("off" if own and not sel.get("exact_only") else "none")
    return {"state": state, "reranker": rr, "tier_reranker": own, "tier": t["tier"], "tier_name": t["name"]}


def reranker_words(state):
    """A reranker_state in a few words, as models show and status print it."""
    if state["state"] == "on":
        return "reranker on (%s)" % state["reranker"]
    if state["state"] == "off":
        return "reranker off (tier %d's %s; hayfind profile set-reranker on)" % (state["tier"],
                                                                                  state["tier_reranker"])
    return "no reranker"


def _gib(x):
    return "%g" % round(float(x), 1)


def reranker_check(profile):
    """doctor's reranker row for `profile` (a config.Profile): (level, message, hint). ok when the reranker is
    on or the tier runs none; info when the profile turned the tier's own reranker off, with the command that
    turns it back on. Reads nothing but the profile and tiers.json."""
    try:
        sel = tiers.select(profile)
    except Exception as e:                                   # noqa: BLE001: doctor still answers without it
        return "warn", "can't tell whether the reranker runs: %s: %s" % (type(e).__name__, e), None
    st = reranker_state(sel)
    where = "tier %d (%s)" % (st["tier"], st["tier_name"])
    if st["state"] == "on":
        floor = sel.get("reranker_min_free_gib")
        return ("ok", "on: a full search reranks its top %d results with %s%s" % (
            C.DEPTH, st["reranker"], " while %s GiB of memory is available" % _gib(floor) if floor is not None
            else ""), None)
    if st["state"] == "off":
        return ("info", "off: %s has a reranker, %s, and the profile turns it off, so a full search answers as a "
                "fast one does" % (where, st["tier_reranker"]), "`hayfind profile set-reranker on` turns it back on")
    return "ok", "none: %s" % ("exact search only" if sel.get("exact_only") else "%s runs no reranker" % where), None


def _no_reranker(tier):
    """The refusal for `on` on a tier without a reranker: names the tier and the tiers that have one."""
    have = ["tier %d (%s)" % (t["tier"], t["name"]) for t in tiers.tiers() if t["reranker"]]
    return "tier %d (%s) has no reranker to turn on%s" % (
        tier["tier"], tier["name"], ": only %s %s one" % (" and ".join(have), "has" if len(have) == 1 else "have")
        if have else "")


def reranker_changes(raw, tier, word):
    """(new profile object, changes): `raw` with models.reranker set for `word` ("on" or "off") on `tier`:
    null for off, the tier's own reranker for on. ValueError for on when the tier has no reranker."""
    if word not in RERANKER_WORDS:
        raise ValueError("on or off, not %r" % (word,))
    want = None
    if word == "on":
        want = tier["reranker"]
        if want is None:
            raise ValueError(_no_reranker(tier))
    new = copy.deepcopy(raw)
    new.setdefault("contract", config.CONTRACT)
    new.setdefault("contract_version", config.CONTRACT_VERSION)
    models = new.get("models") if isinstance(new.get("models"), dict) else {}
    changes = {}
    if models.get("reranker") != want:                       # a missing key counts as null
        changes["models.reranker"] = {"was": models.get("reranker"), "now": want}
        models["reranker"] = want
        new["models"] = models
    return new, changes


def set_reranker(word, dry_run=False, env=None):
    """The work of `profile set-reranker`, as a dict. Raises config.ProfileError when the profile can't be read
    or the result wouldn't load, ValueError for a word other than on or off, or on for a tier without a
    reranker, OSError when the profile can't be written. Nothing is written with dry_run, or when nothing
    changes."""
    w = str(word).strip().lower()
    path, named = profile_path(env)
    raw = _read_raw(path, named)
    now = dict({"contract": config.CONTRACT, "contract_version": config.CONTRACT_VERSION}, **raw)   # {}: no file yet
    tier = tiers.tier_of(config.loads(json.dumps(now), source=str(path), env=env).get("tier"))
    new, changes = reranker_changes(raw, tier, w)
    text = json.dumps(new, indent=2, ensure_ascii=False) + "\n"
    prof = config.loads(text, source=str(path), env=env)      # refuses what wouldn't load, before anything changes
    if changes and not dry_run:
        _write(path, new)
    from hayfind import models as M
    sel = tiers.select(prof, C.P.vec_dir, M.MODELS, M.RERANKERS, lock_of=M.lock_for)
    st = reranker_state(sel)
    out = {"ok": True, "profile": str(path), "tier": tier["tier"], "tier_name": tier["name"], "asked": w,
           "state": st["state"], "reranker": st["reranker"], "tier_reranker": st["tier_reranker"],
           "changes": changes, "dry_run": bool(dry_run), "notes": []}
    out["selection"] = {k: sel[k] for k in ("exact_only", "target", "dtype", "main", "main_from", "main_folder",
                                            "next", "next_folder", "challenger", "reranker",
                                            "reranker_min_free_gib")}
    out["warnings"] = sel["warnings"] + sel["problems"]
    if changes and st["state"] == "off":
        out["notes"].append("a full search answers as a fast one does: no reranker loads (`hayfind profile "
                            "set-reranker on` turns it back on)")
        out["notes"].append("while it is off, replay doesn't score it and hayfind report leaves out its \"keep the "
                            "reranker?\" pair")
    elif changes and st["state"] == "on":
        floor = sel.get("reranker_min_free_gib")
        out["notes"].append("a full search reranks its top %d results with %s%s; a fast search never does"
                            % (C.DEPTH, st["reranker"], " while %s GiB of memory is available" % _gib(floor)
                               if floor is not None else ""))
    return out


def cmd_set_reranker(a):
    try:
        out = set_reranker(a.state, dry_run=a.dry_run)
    except config.ProfileError as e:
        return die(EXIT_PROFILE, "profile set-reranker: %s" % e)
    except ValueError as e:
        return die(EXIT_USAGE, "profile set-reranker: %s" % e)
    except OSError as e:
        return die(EXIT_PROFILE, "profile set-reranker: can't write the profile: %s" % e)
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return EXIT_OK
    where = "tier %d, %s" % (out["tier"], out["tier_name"])
    if out["changes"]:
        print("profile %s: %s the reranker %s (%s)" % (out["profile"], "would turn" if out["dry_run"] else "turned",
                                                       out["asked"], where))
        for k, v in sorted(out["changes"].items()):
            print("  %s: %s -> %s" % (k, json.dumps(v["was"]), json.dumps(v["now"])))
    elif out["asked"] == "off" and not out["tier_reranker"]:
        print("profile %s: tier %d (%s) runs no reranker; nothing changed" % (out["profile"], out["tier"],
                                                                             out["tier_name"]))
    else:
        print("profile %s: the reranker is already %s (%s%s); nothing changed"
              % (out["profile"], out["asked"], where, ": %s" % out["reranker"] if out["reranker"] else ""))
    for n in out["notes"]:
        print("note: %s" % n)
    for w in out["warnings"]:
        print("warning: %s" % w)
    return EXIT_OK

# ------------------------------------------------------------------ models show, challenger-ready


def show():
    from hayfind import models as M
    sel = copy.deepcopy(M.SELECTION)
    out = {k: sel.get(k) for k in ("tier", "tier_name", "exact_only", "target", "dtype", "main", "main_dtype",
                                   "main_from", "next", "challenger", "reranker", "reranker_min_free_gib")}
    out["spaces"] = {}
    for role, key in (("main", M.MAIN), ("next", M.NEXT), ("challenger", M.CHALLENGER)):
        if key:
            out["spaces"][role] = {"key": str(key), "folder": M.vec_folder(key).name, "tag": M.model_tag(key),
                                   "dtype": M.dtype_for(key), "index_peak_gib": tiers.index_peak_gib(key)}
    if sel.get("reranker"):
        out["spaces"]["reranker"] = {"key": sel["reranker"], "tag": M.model_tag(sel["reranker"]),
                                     "query_gib": (tiers.model_info(sel["reranker"]) or {}).get("query_gib")}
    st = reranker_state(sel)
    out["reranker_state"], out["tier_reranker"] = st["state"], st["tier_reranker"]
    mem = tiers.memsize_bytes()
    out["this_mac"] = {"memsize_gib": round(mem / float(tiers.GIB), 1) if mem else None,
                       "picks_tier": tiers.pick(mem)["tier"]}
    out["warnings"] = sel.get("warnings", []) + sel.get("problems", [])
    return out


def challenger_ready():
    """(ready, why): whether the daily challenger step should run."""
    from hayfind import models as M
    key = M.CHALLENGER
    if key is None:
        return False, "no challenger: the profile names none (models.challenger)"
    folder = M.vec_folder(key)
    if not (folder / "vec.db").is_file():
        return False, "%s: no vectors yet in %s (its first build is started by hand)" % (key, folder.name)
    try:
        with open(str(folder / "model.json"), encoding="utf-8") as f:
            lock = json.load(f)
    except (OSError, ValueError):
        lock = None
    if not M.lock_matches(lock, key):
        return False, "%s: %s's model.json doesn't match the row's lock" % (key, folder.name)
    return True, "%s: %s" % (key, folder.name)


def cmd_models(a):
    if a.models_cmd == "show":
        out = show()
        if a.json:
            print(json.dumps(out, ensure_ascii=False, indent=1))
            return EXIT_OK
        print("tier %s (%s)%s" % (out["tier"], out["tier_name"], ": exact search only" if out["exact_only"] else
                                  ", dtype %s" % out["dtype"]))
        for role, s in out["spaces"].items():
            peak = s.get("index_peak_gib") if role != "reranker" else s.get("query_gib")
            print("  %-10s %s%s" % (role, s.get("folder") or s.get("tag"),
                                    "  (measured peak %s GiB)" % peak if peak is not None else ""))
        if out["reranker_state"] == "off":
            print("  %-10s off (tier %s's %s; hayfind profile set-reranker on)" % ("reranker", out["tier"],
                                                                                    out["tier_reranker"]))
        if out["next"]:
            print("  searches keep %s until %s covers every chunk (embed run --model next builds it)"
                  % (out["spaces"]["main"]["folder"], out["spaces"]["next"]["folder"]))
        print("this Mac: %s GiB, which picks tier %s" % (out["this_mac"]["memsize_gib"], out["this_mac"]["picks_tier"]))
        for w in out["warnings"]:
            print("warning: %s" % w)
        return EXIT_OK
    if a.models_cmd == "challenger-ready":
        ready, why = challenger_ready()
        if a.json:
            print(json.dumps({"ready": ready, "why": why}, ensure_ascii=False))
        else:
            print("challenger %s: %s" % ("ready" if ready else "not ready", why))
        return EXIT_OK if ready else EXIT_NONE
    return die(EXIT_USAGE, "models: unknown subcommand %s" % a.models_cmd)

# ------------------------------------------------------------------ the subcommands


def register(sub):
    p = sub.add_parser("profile", help="change the profile: set-tier, set-reranker")
    ps = p.add_subparsers(dest="profile_cmd")
    ps.required = True
    s = ps.add_parser("set-tier", help="write a tier and its models into the profile")
    s.add_argument("tier", help="0-3, exact, small, medium, large, or auto (the tier for this Mac's memory)")
    s.add_argument("--embedder", help="one of the tier's embedder options instead of its default")
    s.add_argument("--dry-run", action="store_true", help="show the change, write nothing")
    s.add_argument("--json", action="store_true")
    s = ps.add_parser("set-reranker", help="turn the tier's reranker off, or on again")
    s.add_argument("state", choices=RERANKER_WORDS,
                   help="off: no reranker, so a full search answers as a fast one does; on: the tier's own "
                        "reranker again")
    s.add_argument("--dry-run", action="store_true", help="show the change, write nothing")
    s.add_argument("--json", action="store_true")

    m = sub.add_parser("models", help="the models the profile runs")
    ms = m.add_subparsers(dest="models_cmd")
    ms.required = True
    s = ms.add_parser("show", help="the tier, the vector spaces and the reranker")
    s.add_argument("--json", action="store_true")
    s = ms.add_parser("challenger-ready", help="exit 0 when the daily challenger step should run")
    s.add_argument("--json", action="store_true")
    return {"profile": cmd_profile, "models": cmd_models}
