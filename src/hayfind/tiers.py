"""tiers.py: the hardware tiers (tiers.json beside this file), the Mac's memory, and which models a profile selects.

    pick(memsize_bytes) -> dict       the tier for a Mac with that much memory (setup's choice), with its embedder
                                      as embedder_for() gives it
    embedder_for(tier, memsize_bytes) -> (key, options)
                                      the embedder a new profile on that tier gets on a Mac with that much memory
    tier_of(name_or_int) -> dict      one tier by number (0-3) or name (exact, small, medium, large)
    index_peak_gib(key) -> float      a model's measured indexing peak in GiB (None: not measured, or no such model)
    display_name(key) -> str          a model's name as texts write it (F2LLM-v2-0.6B)
    select(profile, vec_dir) -> dict  the models a profile selects, and the vector space searches use
    current() -> dict                 select() for this process's profile and state home

A tier is a memory class and the models setup writes for it (embedder, reranker, dtype, the reranker's memory
floor). A tier's embedder_from, where it has one, moves the default inside the tier: from its min_memsize_gib
up, a new profile gets embedder_from's embedder (one of the tier's embedder_options) and the tier's own embedder
is the option; the tier offers the same embedders either way. What runs is the profile's models.* keys, so a
profile already written keeps its embedder whatever the memory; `hayfind profile set-tier` writes a tier's
models into the profile. Tier 0 ("exact") runs no model at all: exact search only, no venv.

Changing the embedder never rebuilds a vector space in place, and searches never move to a space that is
still being built. A vector space is an embedder's key plus its lock (model.json: the row's model, revision,
prompts, dtype, token cap and padding; the folder is <key>-<lock8>). The space searches use is recorded in
<state>/vec/main.json ({key, dtype, lock8, folder, since}) as soon as it holds vectors. When the profile asks for
another space (another embedder, another dtype, or a row that changed since the recorded space was built),
select() keeps `main` on the recorded space and names the profile's as `next`: the embed job builds it in its
own folder beside the old one, and it becomes `main` (the record is rewritten) only when it covers every chunk.
With no record, `main` is the best existing space of the profile's embedder (one that covers every chunk first,
then the one with most chunks), else the profile's own.

Memory: hw.memsize for the tier (with fake models, HAYFIND_FAKE_MEMSIZE_GB stands in); the memory the kernel
counts as available for the reranker's floor (kern.memorystatus_level times hw.memsize; vm_stat's free +
inactive + speculative + purgeable as the fallback; with fake models, HAYFIND_FAKE_FREE_GB stands in).

Standard library only and Python 3.9: the scheduler, setup and status import it on /usr/bin/python3. Importing it
reads nothing and imports nothing from the package.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_FILE = HERE / "tiers.json"
GIB = 2 ** 30
NAMES = ("exact", "small", "medium", "large")
DTYPES = ("bfloat16", "float16")
RECORD_NAME = "main.json"                 # in the state home's vec/ folder: the space searches use
DEFAULT_TIER = "small"                    # a profile without a tier (the profile's own default)
LOCK_FIELDS = ("model", "revision", "dim", "q_prompt", "d_prompt", "encode_kw", "dtype", "max_tokens",
               "pad_multiple")            # the lock of a vector space: model.json without its key and built
SCALED_FLOOR = 3.0 / 8                    # a null reranker floor: at least this share of the Mac's memory
_READ = object()                          # select(record=...): read vec/main.json

_DATA = None

# ------------------------------------------------------------------ the data


def _check(d):
    """The problems of a tiers.json (empty: none)."""
    out = []
    if not isinstance(d, dict) or d.get("contract") != "tiers" or d.get("version") != 1:
        return ["not a tiers file of version 1"]
    ts, ms = d.get("tiers"), d.get("models")
    if not isinstance(ts, list) or [t.get("tier") if isinstance(t, dict) else None for t in ts] != [0, 1, 2, 3]:
        return ["tiers must be the four tiers 0 to 3, in order"]
    if not isinstance(ms, dict):
        return ["models must be an object"]
    for t in ts:
        if t.get("name") != NAMES[t["tier"]]:
            out.append("tier %d must be named %s" % (t["tier"], NAMES[t["tier"]]))
        for k in ("embedder", "reranker"):
            v = t.get(k)
            if v is not None and (ms.get(v) or {}).get("kind") != k:
                out.append("tier %d: %s %r is no %s in models" % (t["tier"], k, v, k))
        opts = t.get("embedder_options") or []
        for v in opts:
            if (ms.get(v) or {}).get("kind") != "embedder":
                out.append("tier %d: option %r is no embedder in models" % (t["tier"], v))
        if t.get("embedder") is not None and t.get("embedder") in opts:
            out.append("tier %d: %r is its embedder and one of its options too" % (t["tier"], t["embedder"]))
        if len(set(opts)) != len(opts):
            out.append("tier %d: an option is listed twice" % t["tier"])
        if t["tier"] and t.get("dtype") not in DTYPES:
            out.append("tier %d: dtype must be one of %s" % (t["tier"], ", ".join(DTYPES)))
    mins = [t.get("min_memsize_gib") for t in ts[1:]]
    mins_ok = ts[0].get("min_memsize_gib") is None and all(isinstance(m, (int, float)) for m in mins) \
        and mins == sorted(mins) and len(set(mins)) == len(mins)
    if not mins_ok:
        out.append("min_memsize_gib: null for tier 0, rising numbers for tiers 1 to 3")
    for t in ts:
        out += _check_from(t, ts, ms, mins_ok)
    for k, m in ms.items():
        if not isinstance(m, dict) or m.get("kind") not in ("embedder", "reranker"):
            out.append("model %r: kind must be embedder or reranker" % k)
    return out


def _check_from(t, ts, ms, mins_ok):
    """The problems of tier `t`'s embedder_from: null (or left out), or {min_memsize_gib, embedder} on a tier
    other than 0 with an embedder, its embedder one of the tier's embedder_options (so it is a known embedder,
    not the tier's own, and the tier offers the same embedders on either side), its threshold a number inside
    the tier's memory: above the tier's own min_memsize_gib and below the next tier's."""
    split = t.get("embedder_from")
    if split is None:
        return []
    where = "tier %d: embedder_from" % t["tier"]
    if t["tier"] == 0 or not t.get("embedder"):
        return ["%s on a tier that runs no embedder" % where]
    if not isinstance(split, dict):
        return ["%s must be null or an object {min_memsize_gib, embedder}" % where]
    out = []
    emb, gib = split.get("embedder"), split.get("min_memsize_gib")
    if not isinstance(emb, str) or (ms.get(emb) or {}).get("kind") != "embedder":
        out.append("%s: embedder %r is no embedder in models" % (where, emb))
    elif emb not in (t.get("embedder_options") or []):
        out.append("%s: embedder %r is not one of the tier's embedder_options" % (where, emb))
    if isinstance(gib, bool) or not isinstance(gib, (int, float)) or not math.isfinite(gib):
        out.append("%s: min_memsize_gib must be a number" % where)
    elif mins_ok:
        low = t["min_memsize_gib"]
        high = ts[t["tier"] + 1]["min_memsize_gib"] if t["tier"] + 1 < len(ts) else None
        if not (gib > low and (high is None or gib < high)):
            out.append("%s: min_memsize_gib %g isn't inside the tier's memory (above %g%s)"
                       % (where, gib, low, ", below %g" % high if high is not None else ""))
    return out


def data():
    """tiers.json, read once and checked; ValueError names what is wrong with it."""
    global _DATA
    if _DATA is None:
        try:
            with open(str(DATA_FILE), encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError) as e:
            raise ValueError("can't read %s: %s" % (DATA_FILE, e))
        bad = _check(d)
        if bad:
            raise ValueError("%s: %s" % (DATA_FILE.name, "; ".join(bad)))
        _DATA = d
    return _DATA


def tiers():
    """The four tiers, 0 to 3 (copies)."""
    return copy.deepcopy(data()["tiers"])


def models():
    """Every model the tiers know: key -> {kind, index_peak_gib, query_gib, download, ...} (a copy)."""
    return copy.deepcopy(data()["models"])


def model_info(key):
    """One model's entry (a copy), None when the tiers don't know it."""
    m = data()["models"].get(key)
    return copy.deepcopy(m) if m is not None else None


def tier_of(name_or_int):
    """One tier (a copy) by its number (0-3, or its digit as a string) or its name, as tiers.json has it (its
    embedder is the one below any embedder_from; embedder_for() gives a Mac's); ValueError otherwise."""
    t = name_or_int
    if isinstance(t, str):
        s = t.strip().lower()
        t = int(s) if s.isdigit() else (NAMES.index(s) if s in NAMES else None)
    if isinstance(t, bool) or not isinstance(t, int) or not 0 <= t < len(NAMES):
        raise ValueError("no tier %r: one of 0 to 3, or %s" % (name_or_int, ", ".join(NAMES)))
    return copy.deepcopy(data()["tiers"][t])


def _gib(memsize_bytes):
    """`memsize_bytes` in GiB; None when it isn't a number above 0."""
    try:
        gib = float(memsize_bytes) / GIB
    except (TypeError, ValueError):
        return None
    return None if math.isnan(gib) or gib <= 0 else gib


def pick(memsize_bytes):
    """The tier for a Mac with `memsize_bytes` of memory: the highest whose min_memsize_gib it reaches (tier 0
    is never picked this way), with embedder and embedder_options as embedder_for() gives them for that memory.
    Memory that can't be read gives tier 0, with `why` saying so."""
    gib = _gib(memsize_bytes)
    if gib is None:
        out = tier_of(0)
        out["why"] = "the Mac's memory can't be read: exact search only"
        return out
    best = None
    for t in data()["tiers"][1:]:
        if gib >= t["min_memsize_gib"]:
            best = t
    out = copy.deepcopy(best)
    out["embedder"], out["embedder_options"] = embedder_for(best["tier"], memsize_bytes)
    out["memsize_gib"] = round(gib, 1)
    return out


def embedder_for(tier, memsize_bytes):
    """(embedder, options): the embedder a new profile on `tier` (its number or name, as tier_of takes it) gets
    on a Mac with `memsize_bytes` of memory, and the other embedders the tier offers (set-tier's --embedder).
    From the tier's embedder_from.min_memsize_gib up (GiB as pick() counts them, so exactly 12 GiB reaches 12)
    that is embedder_from's embedder; below it, without an embedder_from, or when the memory can't be read, the
    tier's own. The tier offers the same embedders either way. Tier 0: (None, []). ValueError for no such tier.
    The one answer to "which embedder does a new tier-N profile get here": setup (through pick) and set-tier
    without --embedder ask it; a profile already written keeps the embedder it names."""
    t = data()["tiers"][tier_of(tier)["tier"]]
    offered = ([t["embedder"]] if t["embedder"] else []) + list(t["embedder_options"] or [])
    emb, split, gib = t["embedder"], t.get("embedder_from"), _gib(memsize_bytes)
    if split and gib is not None and gib >= split["min_memsize_gib"]:
        emb = split["embedder"]
    return emb, [k for k in offered if k != emb]


def index_peak_gib(model_key):
    """A model's measured indexing peak in GiB; None when it isn't measured or the tiers don't know the model."""
    m = data()["models"].get(model_key) or {}
    v = m.get("index_peak_gib")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def display_name(model_key):
    """A model's name as texts write it: its repository's own, without the owner and without the weights' format at
    its end (Nemotron-3-Embed-8B). The key itself when the tiers don't know the model."""
    repo = ((data()["models"].get(model_key) or {}).get("download") or {}).get("repo")
    name = repo.rsplit("/", 1)[-1] if repo else str(model_key)
    return name[:-len("-BF16")] if name.endswith("-BF16") else name

# ------------------------------------------------------------------ the Mac's memory


def _fake():
    return os.environ.get("HAYFIND_FAKE_MODELS") == "1"


def _sysctl(*names):
    out = subprocess.run(["/usr/sbin/sysctl", "-n"] + list(names), capture_output=True, text=True,
                         timeout=10).stdout.split()
    if len(out) != len(names):
        raise ValueError("sysctl gave %d values for %d names" % (len(out), len(names)))
    return [float(x) for x in out]


def memsize_bytes():
    """hw.memsize, the Mac's memory in bytes (None when it can't be read). With fake models,
    HAYFIND_FAKE_MEMSIZE_GB (GiB) stands in."""
    if _fake() and os.environ.get("HAYFIND_FAKE_MEMSIZE_GB"):
        try:
            v = float(os.environ["HAYFIND_FAKE_MEMSIZE_GB"])
        except ValueError:
            return None
        return int(v * GIB) if v > 0 and not math.isinf(v) else None
    try:
        v = _sysctl("hw.memsize")[0]
        if v > 0:
            return int(v)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    try:
        v = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        return int(v) if v > 0 else None
    except (ValueError, OSError, AttributeError):
        return None


def free_gib():
    """Memory the kernel counts as available, in GiB: kern.memorystatus_level (the percentage behind Activity
    Monitor's memory pressure) times hw.memsize. It includes the file cache the kernel reclaims at once, which
    vm_stat's sum leaves out (measured 2026-11-02 on a 64 GiB Mac at 82 % available: that sum was 39 GiB, and
    about 23 once an embedder was loaded). vm_stat_gib() is the fallback when the sysctl can't be read. With fake
    models, HAYFIND_FAKE_FREE_GB stands in."""
    if _fake() and os.environ.get("HAYFIND_FAKE_FREE_GB"):
        return float(os.environ["HAYFIND_FAKE_FREE_GB"])
    try:
        level, total = _sysctl("kern.memorystatus_level", "hw.memsize")
        if 0 < level <= 100 and total > 0:
            return level / 100.0 * total / GIB
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    return vm_stat_gib()


def vm_stat_gib():
    """free + inactive + speculative + purgeable memory in GiB, from /usr/bin/vm_stat (None when it can't run)."""
    try:
        out = subprocess.run(["/usr/bin/vm_stat"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"page size of (\d+) bytes", out)
    page = int(m.group(1)) if m else 16384
    pages = 0
    for name in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"):
        m = re.search(r"^%s:\s+(\d+)" % re.escape(name), out, re.M)
        if m:
            pages += int(m.group(1))
    return pages * page / float(GIB)

# ------------------------------------------------------------------ the record of the space searches use


def read_record(vec_dir):
    """(record, problem): the state home's vec/main.json, or (None, None) when there is none, or (None, why)
    when it can't be used."""
    p = Path(vec_dir) / RECORD_NAME
    try:
        with open(str(p), encoding="utf-8") as f:
            rec = json.load(f)
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as e:
        return None, "%s can't be read (%s)" % (p, e)
    if not isinstance(rec, dict) or not all(isinstance(rec.get(k), str) and rec.get(k)
                                            for k in ("key", "dtype", "lock8", "folder")):
        return None, "%s lacks key, dtype, lock8 or folder" % p
    if os.sep in rec["folder"] or rec["folder"] in (".", ".."):
        return None, "%s names no folder of its own" % p
    return rec, None


def write_record(vec_dir, key, dtype, lock8, folder, since):
    """Records the space searches use (vec/main.json, mode 0600, replaced in one rename). Returns the record."""
    vec_dir = Path(vec_dir)
    rec = {"key": key, "dtype": dtype, "lock8": lock8, "folder": folder, "since": since}
    tmp = vec_dir / (".%s.%d.tmp" % (RECORD_NAME, os.getpid()))
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, (json.dumps(rec, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(str(tmp), str(vec_dir / RECORD_NAME))
    return rec


def lock8_of(lock):
    """The first 8 hex characters of the sha256 of a lock's canonical JSON: the folder's suffix."""
    canon = json.dumps(lock, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:8]


def folder_lock(folder):
    """A vector folder's lock (its model.json's LOCK_FIELDS), None when it has none that can be read."""
    try:
        with open(str(Path(folder) / "model.json"), encoding="utf-8") as f:
            found = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict) or not all(k in found for k in LOCK_FIELDS):
        return None
    return {k: found[k] for k in LOCK_FIELDS}


def _coverage(folder):
    """(complete, covered) from a folder's coverage.json; (False, 0) when there is none."""
    try:
        with open(str(Path(folder) / "coverage.json"), encoding="utf-8") as f:
            cov = json.load(f)
    except (OSError, ValueError):
        return False, 0
    if not isinstance(cov, dict):
        return False, 0
    covered = cov.get("covered") if isinstance(cov.get("covered"), int) else 0
    return cov.get("missing") == 0 and covered > 0, covered


def _space_dtype(lock, key, lock_of):
    """The dtype (bfloat16 or float16) a space's lock was built in: the one whose row lock it equals today, else
    its own dtype field; None when neither says."""
    if lock_of is not None:
        for d in DTYPES:
            try:
                if lock_of(key, d) == lock:
                    return d
            except KeyError:
                return None
    d = lock.get("dtype")
    return d if d in DTYPES else None


def _recorded_space(rec, vec_dir, emb_known, lock_of):
    """(space, why_not) for a record: usable when its model can be loaded, its folder is its own key and lock8,
    holds a vec.db, and (with lock_of) has a model.json whose lock hashes to that lock8."""
    key, folder = rec["key"], rec["folder"]
    if key not in emb_known or rec["dtype"] not in DTYPES:
        return None, "the recorded main space %s is no space this install can load" % folder
    if folder != "%s-%s" % (key, rec["lock8"]):
        return None, "the recorded main space %s isn't named for its key and lock (%s-%s)" % (folder, key,
                                                                                               rec["lock8"])
    d = Path(vec_dir) / folder
    if not (d / "vec.db").is_file():
        return None, "the recorded main space %s is gone" % folder
    lock = None
    if lock_of is not None:
        lock = folder_lock(d)
        if lock is None or lock8_of(lock) != rec["lock8"]:
            return None, "the recorded main space %s has no model.json matching its lock" % folder
    return {"key": key, "dtype": rec["dtype"], "lock8": rec["lock8"], "folder": folder, "lock": lock}, None


def _existing_space(vec_dir, key, own_folder, lock_of):
    """With nothing recorded: the best space of `key` already in vec_dir (vec.db, and a model.json whose lock
    hashes to the folder's suffix): one that covers every chunk first, the profile's own folder next, then the
    most chunks covered, then the newest. None when there is none."""
    best, best_rank = None, None
    try:
        folders = sorted(Path(vec_dir).glob(key + "-*"))
    except OSError:
        return None
    for d in folders:
        suffix = d.name[len(key) + 1:]
        if not re.match(r"^[0-9a-f]{8}$", suffix) or not (d / "vec.db").is_file():
            continue
        lock = folder_lock(d)
        if lock is None or lock8_of(lock) != suffix:
            continue
        dtype = _space_dtype(lock, key, lock_of)
        if dtype is None:
            continue
        complete, covered = _coverage(d)
        try:
            mtime = d.stat().st_mtime
        except OSError:
            mtime = 0
        rank = (complete, d.name == own_folder, covered, mtime)
        if best_rank is None or rank > best_rank:
            best, best_rank = {"key": key, "dtype": dtype, "lock8": suffix, "folder": d.name, "lock": lock}, rank
    return best

# ------------------------------------------------------------------ what a profile selects


def _getter(profile):
    """get(dotted) -> value or None, for a config.Profile or a plain (merged) dict."""
    if isinstance(profile, dict):
        def get(dotted):
            cur = profile
            for part in dotted.split("."):
                if not isinstance(cur, dict) or part not in cur:
                    return None
                cur = cur[part]
            return cur
        return get
    return lambda dotted: profile.get(dotted, None)


def _memsize_gib_quick():
    """The Mac's memory in GiB without a subprocess (the page count; the stand-in under fake models)."""
    if _fake() and os.environ.get("HAYFIND_FAKE_MEMSIZE_GB"):
        b = memsize_bytes()
        return b / float(GIB) if b else None
    try:
        v = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        return v / float(GIB) if v > 0 else None
    except (ValueError, OSError, AttributeError):
        return None


def select(profile, vec_dir=None, embedders=None, rerankers=None, lock_of=None, record=_READ):
    """The models `profile` selects, as a dict:

    tier, tier_name   the profile's tier
    exact_only        True on tier 0, or when the profile names no embedder (or one nobody knows); exact_why says
                      why on a tier that has one (None on tier 0)
    target, dtype     the profile's embedder and the dtype its space is built in (models.dtype, else the tier's);
                      target_lock8 its space's lock8 (with lock_of)
    main, main_dtype  the space searches use: the recorded one (vec/main.json, while it is usable), else with
                      nothing recorded the best existing space of the target (_existing_space), else the target;
                      main_from says which ("record", "existing" or "profile"; None when exact only);
                      main_lock8 and main_folder name its folder, main_lock its lock (from its model.json; None
                      for the profile's own, whose lock is the row's)
    next              the target while its space (key and lock) differs from main's: built beside it, made main
                      at full coverage; next_lock8 and next_folder name its folder
    challenger        models.challenger, unless it is main's or next's key
    reranker          models.reranker; reranker_min_free_gib its memory floor (the profile's
                      memory.reranker_min_free_gib, else the larger of the tier's floor for its reranker, or the
                      model's, and 3/8 of the Mac's memory); reranker_floor_from: profile, tier or scaled
    warnings          what doesn't fit (a tier that names another embedder, an unknown model, a record that
                      can't be used); problems: what makes the selection exact only against the profile's wish

    `embedders` and `rerankers` are the keys that can be loaded (default: the tiers' own models). `lock_of(key,
    dtype)` gives the lock a row defines (models.lock_for); without it spaces are compared by key and dtype
    only, and no folder's model.json is read. `record` stands in for vec/main.json (a dict, or None for none)."""
    get = _getter(profile)
    known = data()["models"]
    emb_known = set(embedders) if embedders is not None else {k for k, m in known.items() if m["kind"] == "embedder"}
    rr_known = set(rerankers) if rerankers is not None else {k for k, m in known.items() if m["kind"] == "reranker"}
    warnings, problems = [], []
    name = get("tier")
    try:
        t = tier_of(DEFAULT_TIER if name is None else name)
    except ValueError as e:
        problems.append("%s: exact search only" % e)
        t = tier_of(0)
    exact_why = problems[0] if problems else None
    want = get("models.dtype")
    if want in DTYPES:
        dtype = want
    else:
        if want not in (None, "auto"):
            warnings.append("models.dtype %r is not auto, %s: the tier's is used" % (want, " or ".join(DTYPES)))
        dtype = t["dtype"]
    exact = t["tier"] == 0
    target = None if exact else get("models.embedder")
    if not exact and target is None:
        exact = True
        exact_why = "models.embedder is null: exact search only"
        warnings.append(exact_why)
    if target is not None and target not in emb_known:
        exact_why = ("models.embedder %r is no embedder this install knows (%s): exact search only"
                     % (target, ", ".join(sorted(emb_known))))
        problems.append(exact_why)
        target, exact = None, True
    tgt8 = None
    if target is not None:
        dtype = dtype or DTYPES[0]
        if target != t["embedder"] and target not in (t["embedder_options"] or []):
            warnings.append("the profile's tier is %s, whose embedder is %s, but models.embedder is %s "
                            "(hayfind profile set-tier sets both)" % (t["name"], t["embedder"], target))
        if lock_of is not None:
            tgt8 = lock8_of(lock_of(target, dtype))
    own = {"key": target, "dtype": dtype, "lock8": tgt8, "folder": ("%s-%s" % (target, tgt8)) if tgt8 else None,
           "lock": None}
    main, main_from, nxt = None, None, None
    if target is not None:
        main, main_from = own, "profile"
        if vec_dir is not None:
            if record is _READ:
                rec, why = read_record(vec_dir)
                if why:
                    warnings.append(why)
            else:
                rec = record
            if rec is not None:
                space, why = _recorded_space(rec, vec_dir, emb_known, lock_of)
                if space is None:
                    warnings.append(why + ": the profile's embedder is used")
                else:
                    main, main_from = space, "record"
            if main_from == "profile" and lock_of is not None:
                space = _existing_space(vec_dir, target, own["folder"], lock_of)
                if space is not None and space["folder"] != own["folder"]:
                    main, main_from = space, "existing"
        if main_from != "profile":
            same = main["key"] == target and (main["lock8"] == tgt8 if lock_of is not None
                                              else main["dtype"] == dtype)
            if same:
                main = dict(main, lock=None) if main["lock"] is not None and lock_of is not None \
                    and main["lock"] == lock_of(target, dtype) else main
            else:
                nxt = own
    challenger = None if exact else get("models.challenger")
    if challenger is not None:
        if challenger not in emb_known:
            warnings.append("models.challenger %r is no embedder this install knows: no challenger" % challenger)
            challenger = None
        elif challenger == (main or {}).get("key") or challenger == (nxt or {}).get("key"):
            challenger = None
    reranker = None if exact else get("models.reranker")
    if reranker is not None and reranker not in rr_known:
        warnings.append("models.reranker %r is no reranker this install knows: no reranker" % reranker)
        reranker = None
    floor, floor_from = None, None
    if reranker is not None:
        floor, floor_from = get("memory.reranker_min_free_gib"), "profile"
        if floor is None:
            floor = t["reranker_min_free_gib"] if reranker == t["reranker"] else None
            if floor is None:
                floor = (known.get(reranker) or {}).get("min_free_gib")
            floor_from = "tier"
            gib = _memsize_gib_quick()
            scaled = round(gib * SCALED_FLOOR, 1) if gib else None
            if scaled is not None and (floor is None or scaled > floor):
                floor, floor_from = scaled, "scaled"
    m = main or {}
    return {"tier": t["tier"], "tier_name": t["name"], "exact_only": exact, "exact_why": exact_why,
            "target": target, "dtype": dtype, "target_lock8": tgt8,
            "main": m.get("key"), "main_dtype": m.get("dtype"), "main_from": main_from, "main_lock8": m.get("lock8"),
            "main_folder": m.get("folder"), "main_lock": m.get("lock"),
            "next": (nxt or {}).get("key"), "next_lock8": (nxt or {}).get("lock8"),
            "next_folder": (nxt or {}).get("folder"), "challenger": challenger,
            "reranker": reranker, "reranker_min_free_gib": floor, "reranker_floor_from": floor_from,
            "warnings": warnings, "problems": problems}


def current():
    """select() for this process's profile and state home, with the rows' locks (models.lock_for), as
    models.refresh() reads it; it changes nothing in the models module (a server's MAIN stays as it loaded)."""
    from hayfind import models as M
    return M._select()
