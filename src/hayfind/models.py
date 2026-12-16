"""models.py: the pinned models, their loaders, and fakes for tests.

The rows are pinned at the revisions an embedding benchmark measured, so the index runs exactly what was
measured. bench_drift() compares them with that benchmark's own files when the profile's bench.dir names
its folder, and lists any difference.

A vector folder is named for its lock: vec/<key>-<lock8>, where lock8 is the first 8 hex characters of
the sha256 of the lock's canonical JSON (model, revision, dim, prompts, encode_kw, dtype, max_tokens,
pad_multiple). A change of model, revision or prompt therefore always gets a new folder and can never
write into an old one.

Importing this module is stdlib-safe (/usr/bin/python3 can call weights_present and vec_folder); torch,
sentence-transformers and numpy are imported only when a model or a fake is built. Every venv process
that imports it runs offline: HF_HUB_OFFLINE, TRANSFORMERS_OFFLINE and TOKENIZERS_PARALLELISM are set here,
before anything can import transformers.

HAYFIND_FAKE_MODELS=1 makes load_embedder/load_reranker return FakeEmbedder/FakeReranker (every unit
test sets it). With fake models only, HAYFIND_FAKE_ENCODE_S adds that many seconds to each fake
encode call, so a test can interrupt an embed run between calls.
"""
from __future__ import annotations

import contextlib
import ctypes
import gc
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from hayfind import common as C  # noqa: E402
from hayfind import tiers as T  # noqa: E402
from hayfind import voyage_model  # noqa: E402

# A search never touches the network, and nothing here may download: the weights come only through
# `hayfind setup --models` (setup's models step, which never imports this module).
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"
# And no library this process loads reports home: the hub's and onnxruntime's telemetry off, as in every child.
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["DO_NOT_TRACK"] = "1"
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

F2_Q = "Instruct: Given a question, retrieve passages that can help answer the question.\nQuery: "

VOYAGE_Q = "Represent the query for retrieving supporting documents: "
VOYAGE_D = "Represent the document for retrieval: "

# One row per embedder: repository, pinned revision, prompts, dimensions; own_class=True when the model class is
# hayfind's own copy (voyage_model.py) instead of the one its repository ships as code (no row loads with
# trust_remote_code); moved_from, a repository id the hub now redirects to `id` (the bench's rows keep the old one).
# The token cap and padding are C.MAX_TOKENS and C.PAD_MULTIPLE, the dtype the profile's (dtype_for); all of them
# are in the lock.
MODELS = {
    "nemotron3-8b": dict(id="nvidia/Nemotron-3-Embed-8B-BF16", rev="d1f2f25730bbd775b99b29185134bc86653bf2d1",
                         q="query: ", d="passage: ", dim=4096),
    "f2llm-v2-4b": dict(id="codefuse-ai/F2LLM-v2-4B", rev="3e5652543fb453386a9bba24d82702da4f3a0427",
                        q=F2_Q, d="", dim=2560),
    "f2llm-v2-0.6b": dict(id="codefuse-ai/F2LLM-v2-0.6B", rev="8786315a8711c242ee03ec67c74dd9ad0a61e2cf",
                          q=F2_Q, d="", dim=1024),
    "voyage-4-nano": dict(id="MongoDB/voyage-4-nano", rev="433ece5e27a1611e9360dd7134ecaaf79fb3681d",
                          q=VOYAGE_Q, d=VOYAGE_D, dim=2048, own_class=True, moved_from="voyageai/voyage-4-nano"),
}
RERANKERS = {"nemotron35-rerank-8b": dict(id="nvidia/Nemotron-3.5-Rerank-8B-BF16",
                                          rev="f88f8d9104726747791283ab156d2fcdb29e90a7")}
TORCH_DTYPES = ("bfloat16", "float16")
FAKE_DIM = 256

# ------------------------------------------------------------------ which models run (the profile, through tiers)


class Space(str):
    """One vector space: a MODELS key (the string itself, so MODELS[space], "%s" % space and JSON work as for the
    key) with the lock that defines it (model.json without key and built) and the dtype it was built in.

    MAIN becomes a Space only when the recorded space searches use has a lock its row doesn't give today (it was
    built in another dtype, or the row changed since); NEXT and CHALLENGER are Spaces then too, so that MAIN and
    NEXT of one key tell apart. Spaces compare by key and lock; a plain key still equals a Space of its key (a
    dict lookup in MODELS needs that), and resolve_key turns a plain key into the role's Space (_as_space).
    lock_row, lock8, vec_folder, model_tag, dtype_for and the loaders all follow a Space's own lock."""

    def __new__(cls, key, lock, dtype):
        s = str.__new__(cls, key)
        s.lock, s.dtype = dict(lock), dtype
        return s

    def __eq__(self, other):
        if isinstance(other, Space):
            return str.__eq__(self, other) and self.lock == other.lock
        return str.__eq__(self, other)

    def __ne__(self, other):
        eq = self.__eq__(other)
        return eq if eq is NotImplemented else not eq

    __hash__ = str.__hash__

    def __reduce__(self):
        return (Space, (str(self), self.lock, self.dtype))


def _fake_dtype(dtype):
    """A fake model's lock dtype: float32 for bfloat16 (the lock fake folders always had), float32-<dtype>
    otherwise, so a change of dtype makes another fake space just as it makes another real one."""
    return "float32" if dtype == "bfloat16" else "float32-%s" % dtype


def lock_for(key, dtype):
    """The lock `key`'s row defines in `dtype`: what model.json holds, without its key and built. Fake
    models get a lock of their own (another model id, dim and dtype), so a fake vector can never land in a real
    folder. KeyError for a key with no row."""
    m = MODELS[key]
    dtype = dtype or TORCH_DTYPES[0]
    fake = fake_models()
    return {"model": ("fake/" + m["id"]) if fake else m["id"], "revision": m["rev"],
            "dim": FAKE_DIM if fake else int(m["dim"]), "q_prompt": m["q"], "d_prompt": m["d"],
            "encode_kw": dict(m.get("encode_kw") or {}), "dtype": _fake_dtype(dtype) if fake else dtype,
            "max_tokens": C.MAX_TOKENS, "pad_multiple": C.PAD_MULTIPLE}


def _select():
    """The profile's selection (tiers.select) over these rows, their locks and this state home's record."""
    return T.select(C.PROFILE, C.P.vec_dir, embedders=MODELS, rerankers=RERANKERS, lock_of=lock_for)


def refresh():
    """Reads the selection (again, after the record changed) and sets MAIN, CHALLENGER, RERANK, NEXT and DTYPE:
    MAIN is the space searches use, NEXT the profile's space while it is being built beside MAIN, CHALLENGER
    and RERANK the profile's (None when it names none). MAIN is a Space when its lock isn't its row's today
    (and then NEXT and CHALLENGER are Spaces too); otherwise every role is a plain key, as before."""
    global SELECTION, MAIN, CHALLENGER, RERANK, NEXT, DTYPE
    SELECTION = _select()
    DTYPE = SELECTION["dtype"] or TORCH_DTYPES[0]
    MAIN, CHALLENGER, RERANK, NEXT = (SELECTION["main"], SELECTION["challenger"], SELECTION["reranker"],
                                      SELECTION["next"])
    lock = SELECTION.get("main_lock")
    if MAIN is not None and lock is not None and lock != lock_for(MAIN, DTYPE):
        MAIN = Space(MAIN, lock, SELECTION["main_dtype"])
        NEXT = Space(NEXT, lock_for(NEXT, DTYPE), DTYPE) if NEXT is not None else None
        CHALLENGER = Space(CHALLENGER, lock_for(CHALLENGER, DTYPE), DTYPE) if CHALLENGER is not None else None
    return SELECTION


def exact_only():
    """True when the profile runs no embedder (tier 0, or no usable models.embedder): exact search only."""
    return bool(SELECTION["exact_only"])


def dtype_for(key):
    """The dtype `key`'s vector space is built in: a Space's own, else the profile's (models.dtype, else its
    tier's)."""
    return key.dtype if isinstance(key, Space) else DTYPE


def _as_space(key):
    """A plain key as the role's Space when MAIN is a Space: the role whose lock is the row's today first (so
    `--model <key>` builds the space the profile asks for), else MAIN, NEXT or CHALLENGER of that key; the
    key itself otherwise."""
    if not isinstance(key, str) or isinstance(key, Space):
        return key
    roles = [r for r in (MAIN, NEXT, CHALLENGER) if isinstance(r, Space) and str.__eq__(r, key)]
    if not roles:
        return key
    today = lock_for(key, DTYPE)
    return ([r for r in roles if r.lock == today] or roles)[0]

# The embedders' load probes: a load can go wrong without an error (a misread config, a missing adapter), so
# every embedder must find the right document for each of these questions before it indexes anything.
# Their Thai is written as escapes, as the tests write Thai.
SANITY_Q = ["how long does sunlight take to reach the earth",
            "Combien de pattes a une araign\u00e9e ?",
            "\u00bfCu\u00e1ntos lados tiene un hex\u00e1gono?",
            "\u0e17\u0e33\u0e44\u0e21\u0e43\u0e1a\u0e44\u0e21\u0e49\u0e08\u0e36\u0e07\u0e40\u0e1b\u0e25\u0e35\u0e48\u0e22\u0e19\u0e2a\u0e35\u0e43\u0e19\u0e24\u0e14\u0e39\u0e43\u0e1a\u0e44\u0e21\u0e49\u0e23\u0e48\u0e27\u0e07"]
SANITY_D = ["Sunlight takes about eight minutes to reach the earth from the sun.",
            "Une araign\u00e9e a huit pattes, alors qu'un insecte n'en a que six.",
            "Un hex\u00e1gono tiene seis lados y seis v\u00e9rtices.",
            "\u0e43\u0e1a\u0e44\u0e21\u0e49\u0e40\u0e1b\u0e25\u0e35\u0e48\u0e22\u0e19\u0e2a\u0e35\u0e43\u0e19\u0e24\u0e14\u0e39\u0e43\u0e1a\u0e44\u0e21\u0e49\u0e23\u0e48\u0e27\u0e07 \u0e40\u0e1e\u0e23\u0e32\u0e30\u0e15\u0e49\u0e19\u0e44\u0e21\u0e49\u0e2b\u0e22\u0e38\u0e14\u0e2a\u0e23\u0e49\u0e32\u0e07\u0e04\u0e25\u0e2d\u0e42\u0e23\u0e1f\u0e34\u0e25\u0e25\u0e4c"]

# The reranker's load probes: (query, [relevant, irrelevant]); the relevant passage must score higher.
RS_CASES = [
    ("What gas do plants take in from the air?", ["Plants take in carbon dioxide from the air and give off oxygen.",
                                                  "Glass is made by melting sand at a very high temperature."]),
    ("How many strings does a violin have?", ["A violin has four strings, tuned a fifth apart.",
                                              "Most clouds are made of tiny drops of water or crystals of ice."]),
    ("Combien de pattes a une araign\u00e9e ?", ["Une araign\u00e9e a huit pattes.",
                                            "La Lune fait le tour de la Terre en un mois environ."]),
    ("\u00bfCu\u00e1ntos lados tiene un hex\u00e1gono?", ["Un hex\u00e1gono tiene seis lados.",
                                           "El agua hierve a cien grados al nivel del mar."]),
    ("\u0e17\u0e33\u0e44\u0e21\u0e43\u0e1a\u0e44\u0e21\u0e49\u0e08\u0e36\u0e07\u0e40\u0e1b\u0e25\u0e35\u0e48\u0e22\u0e19\u0e2a\u0e35\u0e43\u0e19\u0e24\u0e14\u0e39\u0e43\u0e1a\u0e44\u0e21\u0e49\u0e23\u0e48\u0e27\u0e07", ["\u0e43\u0e1a\u0e44\u0e21\u0e49\u0e40\u0e1b\u0e25\u0e35\u0e48\u0e22\u0e19\u0e2a\u0e35\u0e43\u0e19\u0e24\u0e14\u0e39\u0e43\u0e1a\u0e44\u0e21\u0e49\u0e23\u0e48\u0e27\u0e07 \u0e40\u0e1e\u0e23\u0e32\u0e30\u0e15\u0e49\u0e19\u0e44\u0e21\u0e49\u0e2b\u0e22\u0e38\u0e14\u0e2a\u0e23\u0e49\u0e32\u0e07\u0e04\u0e25\u0e2d\u0e42\u0e23\u0e1f\u0e34\u0e25\u0e25\u0e4c",
                                             "\u0e41\u0e21\u0e48\u0e19\u0e49\u0e33\u0e44\u0e2b\u0e25\u0e25\u0e07\u0e2a\u0e39\u0e48\u0e17\u0e30\u0e40\u0e25"]),
    ("how do bees tell each other where flowers are", ["Honeybees dance to show other bees the direction and distance to flowers.",
                                                       "Granite forms when magma cools slowly deep underground."]),
]


def fake_models():
    """Read at call time, so a test can't get real models by importing this module before setting it."""
    return C.FAKE_MODELS or os.environ.get("HAYFIND_FAKE_MODELS") == "1"

# ------------------------------------------------------------------ the lock and the folder


_NO_ROLE = {"main": "no embedder: the profile's tier is exact, or it names no embedder this install knows "
                    "(exact search only)",
            "challenger": "no challenger: the profile names none (models.challenger)",
            "next": "no new vector space is being built: the space searches use is the profile's embedder"}


def resolve_key(name):
    """main | challenger | next | a MODELS key (or a Space) → the key, as the role's Space where it has one.
    KeyError when the role has no model."""
    roles = {"main": MAIN, "challenger": CHALLENGER, "next": NEXT}
    if not isinstance(name, Space) and name in roles:
        if roles[name] is None:
            raise KeyError(_NO_ROLE[name])
        k = roles[name]
    else:
        k = _as_space(name)
    if k not in MODELS:
        raise KeyError("no embedding model %r (main, challenger, next, or one of %s)" % (name, ", ".join(MODELS)))
    return k


def lock_row(key):
    """The model.json content that defines a vector space, without its `built` and `key` fields: a
    Space's own lock, else the key's row in the profile's dtype (lock_for)."""
    if isinstance(key, Space):
        return dict(key.lock)
    return lock_for(key, DTYPE)


def lock8(key):
    return T.lock8_of(lock_row(key))


def model_tag(key):
    """"key@lock8", as the search log records models."""
    if key in RERANKERS:
        return "%s@%s" % (key, RERANKERS[key]["rev"][:8])
    return "%s@%s" % (key, lock8(key))


def vec_folder(key):
    return C.P.vec_dir / ("%s-%s" % (key, lock8(key)))


def lock_matches(found, key):
    """True when a folder's model.json equals the row's lock (built/key and any other note ignored)."""
    want = lock_row(key)
    return isinstance(found, dict) and all(found.get(k) == v for k, v in want.items())


SELECTION = {"main_dtype": None}
MAIN = CHALLENGER = RERANK = NEXT = None
DTYPE = TORCH_DTYPES[0]
refresh()


def coverage_complete(key):
    """True when key's vector folder holds a coverage.json (rewritten by every embed commit) for its lock (when
    it names one) with no chunk missing and at least one covered."""
    try:
        with open(str(vec_folder(key) / "coverage.json"), encoding="utf-8") as f:
            cov = json.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(cov, dict) or cov.get("lock8", lock8(key)) != lock8(key):
        return False
    return cov.get("missing") == 0 and (cov.get("covered") or 0) > 0


def has_vectors(key):
    """True when key's vector folder holds a vec.db, a model.json that matches its lock, and a coverage.json (for
    its lock, when it names one) that counts at least one chunk covered: vectors at any coverage. A folder an
    interrupted first run left empty has none."""
    folder = vec_folder(key)
    if not (folder / "vec.db").is_file():
        return False
    try:
        with open(str(folder / "model.json"), encoding="utf-8") as f:
            found = json.load(f)
        with open(str(folder / "coverage.json"), encoding="utf-8") as f:
            cov = json.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(cov, dict) or cov.get("lock8", lock8(key)) != lock8(key):
        return False
    return lock_matches(found, key) and isinstance(cov.get("covered"), int) and cov["covered"] > 0


def _record_of(key):
    return {"key": str(key), "dtype": dtype_for(key), "lock8": lock8(key), "folder": vec_folder(key).name,
            "since": C.now_iso()}


def would_keep_main():
    """The record keep_main() would write now, without writing it; None when it would write none."""
    if MAIN is None or SELECTION.get("main_from") == "record" or not has_vectors(MAIN):
        return None
    return _record_of(MAIN)


def keep_main():
    """Records MAIN as the space searches use (vec/main.json) when nothing usable is recorded yet and its folder
    holds vectors matching its lock, whatever their coverage: from then on a change of embedder, dtype or row
    builds beside it and never moves searches to an incomplete space. Returns "pinned" or None."""
    rec = would_keep_main()
    if rec is None:
        return None
    T.write_record(C.P.vec_dir, rec["key"], rec["dtype"], rec["lock8"], rec["folder"], rec["since"])
    refresh()
    return "pinned"


def settle(key):
    """After an embed run of `key` that ended 0: the move of the space searches use, which happens only at full
    coverage. When `key` is NEXT and its space now covers every chunk, it becomes MAIN ("promoted": the record
    is rewritten and the selection read again); when it is MAIN and nothing usable is recorded, MAIN is recorded
    as it stands (keep_main: "pinned"). Otherwise None. No folder is ever touched."""
    key = _as_space(key)
    if key is None:
        return None
    if NEXT is not None and key == NEXT and coverage_complete(NEXT):
        rec = _record_of(NEXT)
        T.write_record(C.P.vec_dir, rec["key"], rec["dtype"], rec["lock8"], rec["folder"], rec["since"])
        refresh()
        return "promoted"
    if MAIN is not None and key == MAIN:
        return keep_main()
    return None


def spaces_in_use():
    """The folder names gc must keep beside the rows' own: MAIN's, NEXT's, CHALLENGER's and the recorded one
    (even one that can't be used now), as {folder name: key or None}; a key is given where the folder can be
    opened for its vids."""
    out = {}
    for k in (MAIN, NEXT, CHALLENGER):
        if k is not None:
            out[vec_folder(k).name] = k
    rec, _ = T.read_record(C.P.vec_dir)
    if rec is not None:
        out.setdefault(rec["folder"], None)
    return out

# ------------------------------------------------------------------ memory


class _RUsage(ctypes.Structure):
    _fields_ = [("uuid", ctypes.c_uint8 * 16), ("v", ctypes.c_uint64 * 35)]   # rusage_info_v4


_libproc = None


def footprint_mb():
    """(current, lifetime peak) phys_footprint of this process in MB (bench.footprint_mb): the number
    ram_check.py and Activity Monitor call Memory, Metal/MPS buffers included. Never RSS."""
    global _libproc
    try:
        if _libproc is None:
            _libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
        ru = _RUsage()
        if _libproc.proc_pid_rusage(os.getpid(), 4, ctypes.byref(ru)) != 0:
            return None, None
        return ru.v[7] / 2 ** 20, ru.v[28] / 2 ** 20
    except OSError:
        return None, None


def mps_flush():
    """torch.mps.empty_cache() when torch is already loaded and MPS is in use; never imports torch itself.
    The bench's 46.6 GB lesson: MPS keeps buffers per batch shape until they are flushed."""
    torch = sys.modules.get("torch")
    if torch is None:
        return
    try:
        if torch.backends.mps.is_available():
            torch.mps.empty_cache()
    except Exception:                                # a flush is best effort; never fail a run on it
        pass

# ------------------------------------------------------------------ weights on disk


def hub_cache():
    """The Hugging Face hub cache, by the library's own rules: HF_HUB_CACHE, else HF_HOME/hub, else
    ~/.cache/huggingface/hub."""
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"]).expanduser()
    if os.environ.get("HF_HOME"):
        return Path(os.environ["HF_HOME"]).expanduser() / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def _row(key):
    if key in MODELS:
        return MODELS[key]
    if key in RERANKERS:
        return RERANKERS[key]
    raise KeyError("no pinned model %r" % key)


def snapshot_dir(key):
    """The hub snapshot folder of key's pinned weights: a Space's own model and revision (a recorded space may
    predate today's row), else the row's."""
    if isinstance(key, Space):
        mid, rev = key.lock["model"], key.lock["revision"]
        mid = mid[len("fake/"):] if mid.startswith("fake/") else mid
    else:
        r = _row(key)
        mid, rev = r["id"], r["rev"]
    return hub_cache() / ("models--" + mid.replace("/", "--")) / "snapshots" / rev


def _stat(path):
    return os.stat(path)


WEIGHT_RE = re.compile(r"(\.safetensors|^pytorch_model.*\.bin)$")


def weights_present(key):
    """(ok, why) without loading anything: the pinned snapshot folder exists, and its config and every
    weight file (each shard the index names, and every *.safetensors in the tree, 2_Dense included)
    resolve to non-empty blobs that aren't iCloud-dataless. Only the snapshot folder is looked at (the
    hub's token file sits elsewhere and is never touched). stdlib, seconds."""
    snap = snapshot_dir(key)
    if not snap.is_dir():
        return False, "no snapshot %s (`hayfind setup --models` downloads it)" % snap
    files = []
    for dirpath, dirnames, filenames in os.walk(str(snap)):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for f in filenames:
            files.append(os.path.relpath(os.path.join(dirpath, f), str(snap)))
    if "config.json" not in files:
        return False, "%s: no config.json in the snapshot" % key
    must = {"config.json"} | {f for f in files if WEIGHT_RE.search(os.path.basename(f))}
    idx = snap / "model.safetensors.index.json"
    if idx.exists():
        try:
            with open(str(idx)) as fh:
                shards = set((json.load(fh).get("weight_map") or {}).values())
        except (OSError, ValueError) as e:
            return False, "%s: unreadable model.safetensors.index.json (%s)" % (key, e)
        missing = sorted(s for s in shards if s not in files)
        if missing:
            return False, "%s: shards missing: %s" % (key, ", ".join(missing))
        must |= shards
    if not any(WEIGHT_RE.search(os.path.basename(f)) for f in must):
        return False, "%s: no weight files in the snapshot" % key
    total = 0
    for rel in sorted(must):
        p = os.path.join(str(snap), rel)
        try:
            st = _stat(p)                                    # follows the snapshot's link into blobs/
        except OSError as e:
            return False, "%s: %s doesn't resolve (%s)" % (key, rel, e.strerror or e)
        if st.st_size <= 0:
            return False, "%s: %s is empty" % (key, rel)
        if C.is_dataless(st):
            return False, "%s: %s is evicted (dataless)" % (key, rel)
        total += st.st_size
    n_w = sum(1 for f in must if WEIGHT_RE.search(os.path.basename(f)))
    return True, "%s: %d weight files, %.1f GB" % (key, n_w, total / 1e9)

# ------------------------------------------------------------------ the bench rows (the drift check)


def bench_rows(bench_dir):
    """MODELS and RERANKERS as the bench's own files define them. models.py is plain data and runs in an
    empty namespace; eval_a2.py imports the whole bench, so only its RERANKERS assignment is evaluated."""
    import ast
    import runpy
    bench_dir = Path(bench_dir)
    models = runpy.run_path(str(bench_dir / "models.py"))["MODELS"]
    tree = ast.parse((bench_dir / "eval_a2.py").read_text(encoding="utf-8"))
    rr = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "RERANKERS" for t in node.targets):
            rr = eval(compile(ast.Expression(node.value), "eval_a2.RERANKERS", "eval"),
                      {"__builtins__": {}, "dict": dict})
    if rr is None:
        raise ValueError("no RERANKERS in %s" % (bench_dir / "eval_a2.py"))
    return models, rr


def bench_dir_setting():
    """The profile's bench.dir (the benchmark folder bench_drift reads), expanded; None when it names none."""
    v = C.SETTINGS.get("bench.dir") or C.PROFILE.get("bench.dir", None)
    if not isinstance(v, str) or not v.strip():
        return None
    from hayfind import config
    return Path(config.expand(v))


def bench_drift(bench_dir=None):
    """Every way the rows here differ from the bench's (empty = none). Compares id, revision, prompts and
    encode_kw for the embedders and id and revision for the reranker; a row's moved_from (the id the hub now
    redirects from) counts as its id. `bench_dir` is the benchmark folder; None means the profile's bench.dir,
    and ValueError when that names none either."""
    if not bench_dir:
        bench_dir = bench_dir_setting()
        if bench_dir is None:
            raise ValueError("bench_drift needs the benchmark folder: pass it, or set bench.dir in the profile")
    models, rr = bench_rows(Path(bench_dir))
    out = []
    for key, m in MODELS.items():
        b = models.get(key)
        if b is None:
            out.append("%s: not in the bench's models.py" % key)
            continue
        for ours, theirs in (("id", "id"), ("rev", "rev"), ("q", "q"), ("d", "d")):
            if m[ours] != b.get(theirs) and not (ours == "id" and m.get("moved_from") == b.get(theirs)):
                out.append("%s.%s: %r here, %r in the bench" % (key, ours, m[ours], b.get(theirs)))
        if dict(m.get("encode_kw") or {}) != dict(b.get("encode_kw") or {}):
            out.append("%s.encode_kw differs" % key)
    for key, r in RERANKERS.items():
        b = rr.get(key)
        if b is None:
            out.append("%s: not in eval_a2.RERANKERS" % key)
            continue
        for f in ("id", "rev"):
            if r[f] != b.get(f):
                out.append("%s.%s: %r here, %r in the bench" % (key, f, r[f], b.get(f)))
    return out

# ------------------------------------------------------------------ real models (venv)


def _tolerate_normalize_flag():
    """bench._tolerate_normalize_flag, verbatim in effect: some repos ship 2_Normalize/config.json with
    {"normalize_embeddings": true}, which sentence-transformers 6.1's Normalize() rejects; the flag only
    restates what the module does, so it is accepted."""
    from sentence_transformers.models import Normalize
    if getattr(Normalize, "_bench_tolerant", False):
        return
    init = Normalize.__init__

    def tolerant(self, *args, normalize_embeddings=True, **kw):
        if not normalize_embeddings:
            raise ValueError("a Normalize module configured off: not what any model here ships")
        init(self, *args, **kw)
    Normalize.__init__, Normalize._bench_tolerant = tolerant, True


def _device():
    """The profile's models.device: "mps" or "cpu" as named; "auto" (the default) picks the GPU when there is one."""
    want = C.SETTINGS.get("models.device") or "auto"
    if want != "auto":
        return want
    import torch
    return "mps" if torch.backends.mps.is_available() else "cpu"


def _normalise(v):
    import numpy as np
    v = np.asarray(v, dtype="float32")
    n = np.linalg.norm(v, axis=1, keepdims=True)
    return v / np.where(n == 0, 1, n)


def _torch_dtype(name):
    """The torch dtype for "bfloat16" or "float16" (imports torch)."""
    import torch
    if name not in TORCH_DTYPES:
        raise ValueError("no dtype %r (one of %s)" % (name, ", ".join(TORCH_DTYPES)))
    return getattr(torch, name)


# The configuration keys whose values the libraries resolve as classes: transformers' auto_map (in the model's,
# the tokenizer's and the processors' configurations) and custom_pipelines; sentence-transformers' module "type"
# (modules.json), a router module's "types" and a word-embedding module's "tokenizer_class".
CLASS_REF_KEYS = frozenset(("auto_map", "custom_pipelines", "type", "types", "tokenizer_class"))
# The configuration keys whose values the libraries load by name, as a repository or a folder (relative to the
# working folder first): sentence-transformers' tokenizer_name_or_path (a CLIP module's processor_name), a PEFT
# adapter's base_model_name_or_path, and any other key ending in NAME_REF_SUFFIX, but for the bookkeeping keys
# NAME_REF_BOOKKEEPING, which record where a model came from and load nothing.
NAME_REF_SUFFIX = "_name_or_path"
NAME_REF_KEYS = frozenset(("processor_name",))
NAME_REF_BOOKKEEPING = frozenset(("_name_or_path",))


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def _class_refs(doc):
    """Every string under a CLASS_REF_KEYS key, at any depth of a parsed JSON document."""
    if isinstance(doc, dict):
        for k, v in doc.items():
            if k in CLASS_REF_KEYS:
                yield from _strings(v)
            yield from _class_refs(v)
    elif isinstance(doc, list):
        for v in doc:
            yield from _class_refs(v)


def _name_refs(doc):
    """Every value, other than null, of a name key (NAME_REF_SUFFIX, NAME_REF_KEYS) at any depth of a parsed JSON
    document."""
    if isinstance(doc, dict):
        for k, v in doc.items():
            if isinstance(k, str) and k not in NAME_REF_BOOKKEEPING and v is not None and (
                    k.endswith(NAME_REF_SUFFIX) or k in NAME_REF_KEYS):
                yield v
            yield from _name_refs(v)
    elif isinstance(doc, list):
        for v in doc:
            yield from _name_refs(v)


def _refuse_other_repositories(snap):
    """ValueError naming the file when a configuration in the pinned folder names code in another repository: a
    class reference "org/name--module.Class", or a name key's value (_name_refs: a repository or folder the
    library loads by that name), each of which the libraries look for as a folder relative to the working folder
    first, then in the cache at no pinned revision. Read: modules.json and every *.json with "config" in its name,
    at any depth, in a folder whose name starts with a dot too (a module loads from whatever folder modules.json
    names), each name compared in any letter case (a case-insensitive volume finds a file named in another); a
    file that doesn't parse is left to the library."""
    for dirpath, dirnames, filenames in os.walk(str(snap)):
        dirnames.sort()
        for f in sorted(filenames):
            name = f.casefold()
            if not name.endswith(".json") or not (name == "modules.json" or "config" in name):
                continue
            path = os.path.join(dirpath, f)
            try:
                with open(path, encoding="utf-8") as fh:
                    doc = json.load(fh)
            except (OSError, ValueError):
                continue
            refs = [ref for ref in _class_refs(doc) if "--" in ref] + list(_name_refs(doc))
            if refs:
                raise ValueError("%s names code in another repository (%r); only the pinned repository's "
                                 "own code loads" % (path, refs[0]))


def _pinned_folder(key):
    """The absolute folder the loaders read: snapshot_dir(key), the pinned revision's own snapshot in the hub
    cache, which weights_present checks. A repository name ("org/name") would first be looked for as a folder
    relative to the working folder, which could hold other files at any revision; an absolute folder never is.
    FileNotFoundError (an OSError) naming the folder when the cache doesn't hold the revision; ValueError naming
    the file when the folder's configuration names code in another repository (_refuse_other_repositories),
    which would be looked for the same way."""
    import errno
    snap = snapshot_dir(key)
    if not snap.is_dir():
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(snap))
    _refuse_other_repositories(snap)
    # A cache named by a relative path is taken against the working folder the load starts in, as before: the
    # library itself runs in a load folder of its own (_load_folder).
    return str(snap) if snap.is_absolute() else os.path.join(os.getcwd(), str(snap))


# Every model loads in a working folder of its own. The libraries look for a name a configuration gives (a
# repository "org/name", a tokenizer's or a module's folder) as a folder relative to the working folder before
# anything else, and the refusal above reads only the files it knows of. So each load runs in a fresh, empty folder
# made for it in the state folder (0700, model-load-<pid>-...), never in the folder the process started in (the
# home folder, for every job and the server), and the process goes back and the folder goes once the load has
# ended, however it ended. A folder a killed load left is removed by the next load. When no folder can be made
# there, the load runs in an empty folder this account can't write to (_spare_folder), which stays as it was.
LOAD_FOLDER_PREFIX = "model-load-"
_LOAD_FOLDER = re.compile(r"model-load-(\d+)-")
_IN_USE = set()                             # the load folders this process's loads are running in now
SPARE_FOLDER = "/var/empty"                 # where a load runs when none can be made (a full disk, say)


def _spare_folder():
    """SPARE_FOLDER when it is a folder that holds nothing and this process can't write to, so a name looked for
    there finds nothing either; else None."""
    try:
        if os.path.isdir(SPARE_FOLDER) and not os.listdir(SPARE_FOLDER) and not os.access(SPARE_FOLDER, os.W_OK):
            return SPARE_FOLDER
    except OSError:
        pass
    return None


def _pid_alive(pid):
    """False when no process has `pid`: none is running under it, or none could (0, or a number too large for a
    process id); True otherwise, another user's process included."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (OverflowError, ValueError):     # too large for a process id
        return False
    except OSError:                         # another user's process, say: alive
        return True
    return True


def _sweep_load_folders(state):
    """Removes the load folders in `state` whose process is gone (a load killed before its end), and those named
    for this process that none of its loads is running in (an earlier process's with the same id); a folder of
    another live process, one a load is running in, and anything else stay."""
    try:
        names = os.listdir(state)
    except OSError:
        return
    for name in names:
        m = _LOAD_FOLDER.match(name)
        if not m:
            continue
        path = os.path.join(state, name)
        pid = int(m.group(1))
        if path in _IN_USE or (pid != os.getpid() and _pid_alive(pid)):
            continue
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)


@contextlib.contextmanager
def _load_folder():
    """The body runs with a fresh, empty working folder made for it in the state folder (C.HOME, which only setup
    makes: an OSError when it isn't there, and nothing is made); afterwards the process is back in the working
    folder it had (by an open descriptor; when that folder can't be opened, by its path; when that can't be had
    either, the home folder) and the folder is removed, whatever the body did. When the state folder is there but
    no folder can be made in it (a full disk, say), the body runs in _spare_folder() instead, and the OSError
    stands when there is none. The working folder is the process's: nothing else runs while a model loads."""
    import errno
    state = str(C.HOME)
    _sweep_load_folders(state)
    try:
        folder = tempfile.mkdtemp(prefix="%s%d-" % (LOAD_FOLDER_PREFIX, os.getpid()), dir=state)
    except OSError as e:
        run_in = _spare_folder() if e.errno != errno.ENOENT else None
        if run_in is None:
            raise
        folder = None
    else:
        run_in = folder
        _IN_USE.add(folder)
    try:
        if folder is not None:
            os.chmod(folder, 0o700)
        back, where = None, None
        try:
            back = os.open(".", os.O_RDONLY)
        except OSError:
            try:
                where = os.getcwd()
            except OSError:
                where = os.path.expanduser("~")
        try:
            os.chdir(run_in)
            try:
                yield run_in
            finally:
                if back is not None:
                    os.fchdir(back)
                else:
                    os.chdir(where)
        finally:
            if back is not None:
                os.close(back)
    finally:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
            _IN_USE.discard(folder)


class Embedder:
    """A pinned SentenceTransformer, loaded as bench.load_model does, from its space's lock (lock_row: the
    model, revision, prompts and dtype the space was built with; bf16, or fp16 where the profile's tier says
    so) on MPS, max_seq_length capped at the lock's token cap (1024), inputs padded to its multiple (64; caps
    the MPS buffer shapes). No load runs code from the model's repository: trust_remote_code is always off, a row
    with own_class gets its model class from voyage_model through sentence-transformers' module_classes, and
    _check_own_class and _no_repository_code check what loaded."""

    def __init__(self, key):
        from sentence_transformers import SentenceTransformer
        lk = lock_row(key)                  # the space's own lock: a recorded space may predate today's row
        self.key = key
        self.row = dict(MODELS[key], id=lk["model"], rev=lk["revision"], q=lk["q_prompt"], d=lk["d_prompt"],
                        encode_kw=dict(lk["encode_kw"] or {}), dim=lk["dim"])
        _tolerate_normalize_flag()
        t0 = time.time()
        self.device = _device()
        self.dtype = lk["dtype"]
        folder, dtype = _pinned_folder(key), _torch_dtype(self.dtype)
        with _load_folder():
            if self.row.get("own_class"):
                self.model = SentenceTransformer._load_with_module_classes(
                    folder, {voyage_model.MODULE_TYPE: voyage_model.transformer_module()}, revision=self.row["rev"],
                    device=self.device, local_files_only=True, trust_remote_code=False, model_kwargs={"dtype": dtype})
            else:
                self.model = SentenceTransformer(folder, revision=self.row["rev"], device=self.device,
                                                 local_files_only=True, trust_remote_code=False,
                                                 model_kwargs={"dtype": dtype})
        if self.row.get("own_class"):
            _check_own_class(self.model, self.row["dim"])
        _no_repository_code()
        cap = int(lk["max_tokens"])
        self.model.max_seq_length = min(cap, self.model.max_seq_length or cap)
        mod = self.model[0]
        self.pad = 0
        if hasattr(mod, "processing_kwargs"):                    # ST 6 Transformer module
            pk = dict(mod.processing_kwargs or {})
            pk["text"] = dict(pk.get("text", {}), pad_to_multiple_of=int(lk["pad_multiple"]))
            mod.processing_kwargs = pk
            self.pad = int(lk["pad_multiple"])
        self.load_s = time.time() - t0
        self.dim = int(self.row["dim"])
        self.max_tokens = int(self.model.max_seq_length)

    def _encode(self, texts, prompt, batch_size):
        v = self.model.encode(list(texts), prompt=prompt, batch_size=batch_size, convert_to_numpy=True,
                              normalize_embeddings=True, show_progress_bar=False,
                              **dict(self.row.get("encode_kw") or {}))
        return _normalise(v)

    def encode_queries(self, texts):
        return self._encode(texts, self.row["q"], C.ENCODE_BATCH)

    def encode_docs(self, texts, on_batch=None):
        """Vectors for texts, in encode calls of YIELD_EVERY texts at batch_size ENCODE_BATCH. After each call
        on_batch(n_done) runs; when it returns False the vectors done so far are returned (fewer rows)."""
        return _encode_in_calls(lambda part: self._encode(part, self.row["d"], C.ENCODE_BATCH),
                                texts, self.dim, on_batch)

    def count_tokens(self, texts):
        tok, prompt, n = self.model.tokenizer, self.row["d"], 0
        for i in range(0, len(texts), 256):
            enc = tok([prompt + t for t in texts[i:i + 256]], truncation=True, max_length=self.max_tokens)
            n += sum(len(x) for x in enc["input_ids"])
        return n

    def lock_row(self):
        return lock_row(self.key)

    def unload(self):
        self.model = None
        gc.collect()
        mps_flush()


class Reranker:
    """A pinned CrossEncoder, loaded as eval_a2.load_reranker does (max_length 1024), in the profile's dtype
    (bf16 on the tier that has a reranker)."""

    def __init__(self, key):
        from sentence_transformers import CrossEncoder
        self.key, self.row = key, RERANKERS[key]
        t0 = time.time()
        self.device = _device()
        folder, dtype = _pinned_folder(key), _torch_dtype(DTYPE)
        with _load_folder():
            self.model = CrossEncoder(folder, revision=self.row["rev"], device=self.device,
                                      max_length=1024, trust_remote_code=False,
                                      local_files_only=True,
                                      model_kwargs={"dtype": dtype})
        _no_repository_code()
        self.load_s = time.time() - t0

    def score(self, query, passages, batch_size=C.ENCODE_BATCH):
        if not passages:
            return []
        s = self.model.predict([(query, p[:C.RR_CHARS]) for p in passages], batch_size=batch_size,
                               show_progress_bar=False)
        return [float(x) for x in s]

    def unload(self):
        self.model = None
        gc.collect()
        mps_flush()


# What transformers imports a model repository's own code as (transformers_modules.<repository>.<file>).
REPOSITORY_CODE = "transformers_modules."


def _no_repository_code():
    """RuntimeError, naming the module, when any of a model repository's own code is imported in this process.
    Every Embedder and Reranker load ends with it, so no load runs repository code unseen."""
    got = sorted(n for n in list(sys.modules) if n.startswith(REPOSITORY_CODE))
    if got:
        raise RuntimeError(got[0])


def _check_own_class(model, dim):
    """RuntimeError unless the SentenceTransformer `model` holds voyage_model.model_class() itself, with a head `dim`
    wide and no layer's attention causal (the class's own post_init sets every one to False)."""
    inner = getattr(model[0], "auto_model", None)
    head = getattr(getattr(inner, "linear", None), "out_features", None)
    layers = list(getattr(getattr(inner, "model", None), "layers", None) or [])
    causal = sorted(set(repr(getattr(getattr(x, "self_attn", None), "is_causal", None)) for x in layers))
    if type(inner) is not voyage_model.model_class() or head != int(dim) or causal != ["False"]:
        raise RuntimeError("%s.%s" % (type(inner).__module__, type(inner).__qualname__), head, causal)


def _encode_in_calls(encode, texts, dim, on_batch):
    import numpy as np
    texts = list(texts)
    out, done = [], 0
    for i in range(0, len(texts), C.YIELD_EVERY):
        part = texts[i:i + C.YIELD_EVERY]
        out.append(encode(part))
        done += len(part)
        if on_batch is not None and on_batch(done) is False:
            break
    if not out:
        return np.zeros((0, dim), dtype="float32")
    return np.concatenate(out).astype("float32", copy=False)

# ------------------------------------------------------------------ fakes (no torch)


_TOKEN = re.compile(r"[฀-๿]+|\w+", re.UNICODE)    # a Thai run whole (\w splits it at its marks)


def _fake_tokens(text):
    """Words of two or more characters, case-folded; a Thai run becomes its character bigrams (as the full-text
    index splits Thai), so Thai text without spaces still shares tokens with a Thai query. One-letter words go:
    an article repeated in a short sentence would otherwise outscore a word a question shares with its answer."""
    out = []
    for w in _TOKEN.findall(C.nfc(text or "").casefold()):
        if C.THAI.match(w):
            out.extend(C.thai_bigrams(w).split())
        elif len(w) > 1:
            out.append(w)
    return out


def _fake_slow():
    try:
        return max(0.0, float(os.environ.get("HAYFIND_FAKE_ENCODE_S", "0")))
    except ValueError:
        return 0.0


class FakeEmbedder:
    """Hashing bag of words, FAKE_DIM dimensions, L2-normalised; each token adds ±1 in two buckets, which
    halves the effect of a collision. Deterministic across processes (sha1, never Python's salted hash).
    Needs numpy, never torch. It passes sanity() like a real model must."""

    def __init__(self, key):
        self.key, self.row = key, MODELS[key]
        self.dim, self.max_tokens, self.load_s, self.pad, self.device = FAKE_DIM, C.MAX_TOKENS, 0.0, 0, "fake"
        self.calls = 0

    def _vec(self, text):
        import numpy as np
        v = np.zeros(FAKE_DIM, dtype="float32")
        for t in _fake_tokens(text):
            h = hashlib.sha1(t.encode("utf-8")).digest()
            for j in (0, 4):
                v[int.from_bytes(h[j:j + 3], "big") % FAKE_DIM] += 1.0 if h[j + 3] & 1 else -1.0
        return v

    def _encode(self, texts):
        import numpy as np
        self.calls += 1
        slow = _fake_slow()
        if slow:
            time.sleep(slow)
        if not texts:
            return np.zeros((0, FAKE_DIM), dtype="float32")
        return _normalise(np.stack([self._vec(t) for t in texts]))

    def encode_queries(self, texts):
        return self._encode(list(texts))

    def encode_docs(self, texts, on_batch=None):
        return _encode_in_calls(self._encode, texts, FAKE_DIM, on_batch)

    def count_tokens(self, texts):
        return sum(len(_fake_tokens(t)) for t in texts)

    def lock_row(self):
        return lock_row(self.key)

    def unload(self):
        pass


class FakeReranker:
    """Token overlap: the share of the query's tokens the passage holds, plus a little for density."""

    def __init__(self, key):
        self.key, self.row, self.load_s, self.device = key, RERANKERS[key], 0.0, "fake"

    def score(self, query, passages, batch_size=C.ENCODE_BATCH):
        q = set(_fake_tokens(query))
        out = []
        for p in passages:
            toks = _fake_tokens(p[:C.RR_CHARS])
            hit = len(q & set(toks))
            out.append(float(hit) / max(1, len(q)) + 0.01 * hit / max(1.0, len(toks) ** 0.5))
        return out

    def unload(self):
        pass


def load_embedder(key):
    key = resolve_key(key)
    return FakeEmbedder(key) if fake_models() else Embedder(key)


def load_reranker(key=None):
    """The profile's reranker (RERANK, read at call time) or `key`; KeyError when there is none."""
    key = RERANK if key is None else key
    if key not in RERANKERS:
        raise KeyError("no reranker %r" % key)
    return FakeReranker(key) if fake_models() else Reranker(key)


def sanity(emb):
    """(ok, scores): each SANITY_Q must rank its own SANITY_D first (in all four languages), and the vectors must have
    the lock's dim and token cap. A broken load fails here instead of filling an index with noise."""
    q = emb.encode_queries(SANITY_Q)
    s = q @ emb.encode_docs(SANITY_D).T
    ok = all(int(s[i].argmax()) == i for i in range(len(SANITY_Q)))
    want = lock_row(emb.key)
    if s.shape != (len(SANITY_Q), len(SANITY_D)) or q.shape[1] != want["dim"] or emb.dim != want["dim"] \
            or emb.max_tokens != want["max_tokens"]:
        ok = False
    return ok, [[round(float(x), 3) for x in row] for row in s]


def rsanity(rr):
    """(ok, scores): for every RS_CASES pair the relevant passage must score higher."""
    rows = []
    for q, (good, bad) in RS_CASES:
        rows.append([round(x, 3) for x in rr.score(q, [good, bad], batch_size=2)])
    return all(r[0] > r[1] for r in rows), rows
