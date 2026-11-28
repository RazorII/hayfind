"""cmd_tier.py: the profile's tier and the models it runs.

    profile set-tier TIER|auto [--embedder KEY] [--dry-run] [--json]
    models show [--json]
    models challenger-ready [--json]

set-tier writes a tier (0-3, exact, small, medium or large; auto: the tier for this Mac's memory) and its models
into the profile in use (HAYFIND_PROFILE, else ~/.config/hayfind/profile.json): models.embedder (the tier's,
or --embedder, one of the tier's options), models.reranker (the tier's), and drops a models.challenger that
would equal the new embedder. Every other key is kept as written. It never rebuilds a vector space in place
and never moves searches to an incomplete space: first it records the space searches use now (vec/main.json)
if nothing is recorded yet and that space holds vectors, at any coverage (models.keep_main), so searches keep
it while the embed job (`embed run --model next`) builds the new space in its own folder beside it; the new one
takes over only once it covers every chunk (models.settle). Only with no vectors anywhere is the new embedder's
space the one searches use from the start. --dry-run reports what the real run would do, the record it would
write included, and writes nothing. Exit 0 written (or shown, --dry-run), 2 usage (an unknown tier, an embedder
the tier doesn't offer), 3 the profile can't be written or wouldn't load.

models show prints what the profile selects: the tier, the space searches use, one being built beside it, the
challenger and the reranker, with their measured memory, and the tier this Mac's memory would pick.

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
        tier = tiers.tier_of(word)
    path, named = profile_path(env)
    raw = _read_raw(path, named)
    new, changes = tier_changes(raw, tier, embedder)
    text = json.dumps(new, indent=2, ensure_ascii=False) + "\n"
    prof = config.loads(text, source=str(path), env=env)      # refuses what wouldn't load, before anything changes
    out = {"ok": True, "profile": str(path), "tier": tier["tier"], "tier_name": tier["name"], "changes": changes,
           "dry_run": bool(dry_run), "pinned": None, "notes": []}
    if tier.get("why"):
        out["notes"].append(tier["why"])
    info = tiers.model_info((new.get("models") or {}).get("embedder")) if tier["tier"] else None
    if info and info.get("remote_code"):
        out["notes"].append("%s runs its repository's own Python code when it loads" % new["models"]["embedder"])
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
    p = sub.add_parser("profile", help="change the profile: set-tier")
    ps = p.add_subparsers(dest="profile_cmd")
    ps.required = True
    s = ps.add_parser("set-tier", help="write a tier and its models into the profile")
    s.add_argument("tier", help="0-3, exact, small, medium, large, or auto (the tier for this Mac's memory)")
    s.add_argument("--embedder", help="one of the tier's embedder options instead of its default")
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
