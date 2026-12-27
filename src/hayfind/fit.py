"""fit.py: does this model fit this Mac?

    check(model, total_bytes, free_gib=None) -> Fit     one embedder on a Mac with that much memory
    default(total_bytes, free_gib=None) -> Fit          the embedder a new profile gets on that Mac
    reranker(model, floor_gib, total_bytes) -> Fit      a reranker, by its own memory floor
    when(profile, build_now=False) -> str               which second sentence a tight model gets (a key of TEXT_WHEN)
    sentences(fit, when=None, night=None) -> [str]      what to say about it; nothing for a model that fits
    report(profile, total_bytes, free_gib) -> dict      `hayfind models check`, as data

What counts is the memory the scheduler waits for before it starts a first index (scheduler.floor_gib: the model's
measured indexing peak plus the scheduler's own margin), against all of the Mac's memory:

    won't run   the floor is above the Mac's memory, so the first index would never start
    tight       the floor is above TIGHT_PERCENT of it: it starts only when little else is in memory
    fits        anything else; nothing is said about it

There is no verdict (None) without a model, for a model whose indexing peak nobody measured, and when the Mac's
memory can't be read; `why` says which. The memory that is free now never changes the verdict, since it changes by
the minute: it only decides whether the sentence about it is shown on a Mac where the model fits.

check(), default(), reranker() and when() are pure and hold no text, so setup, the overview, the setup server and
the commands can't disagree. The wording is in the TEXT_ constants; only sentences() and cmd_check() use it.

Standard library only and Python 3.9. Importing it reads nothing.
"""
from __future__ import annotations

from collections import namedtuple

from hayfind import config
from hayfind import scheduler
from hayfind import tiers

FITS, TIGHT, WONT_RUN = "fits", "tight", "won't run"
TIGHT_PERCENT = 60                       # of the Mac's whole memory, by the floor and not by the peak

# Why there is no verdict.
NO_MODEL, NOT_MEASURED, MEMORY_UNKNOWN = "no model", "not measured", "memory unknown"

# The approved wording (SETUP-3).
TEXT_FLOOR = ("hayfind starts the first index only while about %(floor)s GB of this Mac's %(mem)s GB is free. Quit the "
              "apps you don't need before you leave the Mac, or choose exact search only.")
TEXT_TIGHT = ("%(model)s takes about %(peak)s GB while it indexes, and this Mac has %(mem)s GB. It runs, but while it "
              "does, most of the memory is in use and other apps can slow down.")
TEXT_WHEN = {
    "idle": "hayfind does the first index only while you're away and the Mac is on power.",
    "night": "hayfind does the first index only from %(from)s to %(to)s. If you use the Mac then, you'll notice it.",
    "now": "The first index runs while you use the Mac, so you'll notice it until it's done.",
}
TEXT_WONT_RUN = ("%(model)s needs about %(peak)s GB while it indexes, and this Mac has %(mem)s GB. hayfind would never "
                 "start indexing with it.")
TEXT_FITS = "%(model)s fits this Mac."

# A reranker that would never load, and the lines of `models check` around the sentences above.
TEXT_RERANKER = ("%(model)s loads only while %(floor)s GB is free, and this Mac has %(mem)s GB. hayfind would never "
                 "load it.")
TEXT_MAC = "This Mac: %s GB memory"
TEXT_FREE = ", %s GB is free now"
TEXT_NO_MEMORY = "This Mac's memory can't be read, so hayfind can't say which models fit."
TEXT_NEEDS = "needs %s GB free to index"
TEXT_ROLES = {"embedder": "your model", "challenger": "your challenger"}
TEXT_EXACT = "Your profile uses exact search only, so no model runs."


class Fit(namedtuple("Fit", "model verdict why peak_gib floor_gib total_gib free_gib")):
    """One model on one Mac. verdict: FITS, TIGHT, WONT_RUN or None (`why` then says why). peak_gib: its measured
    indexing peak; floor_gib: the free memory hayfind waits for; total_gib: the Mac's memory; free_gib: what is free
    now. Unrounded GiB, None when unknown."""
    __slots__ = ()

    @property
    def waiting(self):
        """Is less memory free now than hayfind waits for? None when nobody can tell."""
        if self.floor_gib is None or self.free_gib is None:
            return None
        return self.free_gib < self.floor_gib

    @property
    def say_floor(self):
        """Is the sentence about free memory shown? Always for a tight model; for one that fits, while less than
        its floor is free."""
        return self.verdict == TIGHT or (self.verdict == FITS and self.waiting is True)


def _verdict(floor, total):
    """Rounded far below what anybody measures: 7.2 of 12 is exactly 60 %, and a float's last bit mustn't decide."""
    if floor > total:
        return WONT_RUN
    return TIGHT if round(floor * 100 - total * TIGHT_PERCENT, 6) > 0 else FITS


def _fit(model, peak, floor, total, free, missing):
    if floor is None:
        return Fit(model, None, missing, peak, None, total, free)
    if total is None:
        return Fit(model, None, MEMORY_UNKNOWN, peak, floor, None, free)
    return Fit(model, _verdict(floor, total), None, peak, floor, total, free)


def check(model, total_bytes, free_gib=None):
    """The Fit of embedder `model` (its key; None: exact search only) on a Mac with `total_bytes` of memory
    (tiers.memsize_bytes()), `free_gib` of it free now (tiers.free_gib(); None: not asked, or unknown)."""
    floor, _note = scheduler.floor_gib([model], tiers.index_peak_gib)
    return _fit(model, tiers.index_peak_gib(model), floor, tiers._gib(total_bytes), free_gib,
                NOT_MEASURED if model else NO_MODEL)


def default(total_bytes, free_gib=None):
    """The Fit of the embedder a new profile gets on that Mac (tiers.pick), which a tight verdict never changes."""
    return check(tiers.pick(total_bytes)["embedder"], total_bytes, free_gib)


def reranker(model, floor_gib, total_bytes):
    """The Fit of reranker `model`, which only a search loads, and only while `floor_gib` is free (tiers.select's
    reranker_min_free_gib). It is no part of an embedder's verdict."""
    return _fit(model, None, floor_gib, tiers._gib(total_bytes), None, NOT_MEASURED if model else NO_MODEL)


def when(profile, build_now=False):
    """The key of TEXT_WHEN for the schedule in `profile` (a config.Profile): "now" when the person chose to build
    the first index now, else "idle" or "night"; None when the schedule does no big jobs."""
    if build_now:
        return "now"
    big = config.schedule_in_force(profile)[0]
    return big if big in TEXT_WHEN else None

# ------------------------------------------------------------------ the words


def gb(gib):
    """A figure as the texts write it: 7.2, 16, 16.7."""
    return "%g" % round(float(gib), 1)


def about(gib):
    """A peak after "about": 3.8, and whole from 10 on (24.3 is about 24)."""
    return gb(gib) if gib < 10 else "%.0f" % gib


def _words(f):
    return {"model": tiers.display_name(f.model), "mem": gb(f.total_gib), "floor": gb(f.floor_gib),
            "peak": None if f.peak_gib is None else about(f.peak_gib)}


def _paragraphs(f, when=None, night=None):
    """sentences(), each as the list of its texts."""
    if f.verdict is None:
        return []
    if f.verdict == WONT_RUN:
        out = [TEXT_WONT_RUN % _words(f)]
        own = default(f.total_gib * tiers.GIB)
        if own.verdict in (FITS, TIGHT):
            out.append((TEXT_FITS if own.verdict == FITS else TEXT_TIGHT) % _words(own))
        return [out]
    out = [[TEXT_FLOOR % _words(f)]] if f.say_floor else []
    if f.verdict == TIGHT:
        out.append([TEXT_TIGHT % _words(f)])
        if when is not None:
            start, _dash, end = (night or "").partition("-")
            out.append([TEXT_WHEN[when] % {"from": start, "to": end}])
    return out


def sentences(f, when=None, night=None):
    """What to say about an embedder's Fit, one sentence group per item; [] for a model that fits while enough memory
    is free, and without a verdict. `when`: a key of TEXT_WHEN once a schedule is chosen; "night" needs `night`, its
    hours as schedule.night has them (23:00-07:00). A refusal ends with the Mac's own default: that it fits, or what
    is tight about it, never "fits" for a tight one."""
    return [" ".join(p) for p in _paragraphs(f, when, night)]


def reranker_refusal(f):
    """Why a reranker whose Fit is WONT_RUN isn't turned on."""
    return TEXT_RERANKER % _words(f)

# ------------------------------------------------------------------ hayfind models check


def report(profile, total_bytes, free_gib):
    """Every embedder hayfind knows on that Mac, the ones `profile` names among them:

    {total_gib, free_gib, default, exact_only, when, models: [{role, name, say, ...a Fit's fields}]}

    role: "embedder" or "challenger" for the profile's own, which come first, else None; say: sentences(), for the
    profile's own only, without what an earlier row says already. The schedule's sentence isn't among them (`when`
    names it)."""
    exact = tiers.select(profile)["tier"] == 0 or not profile.get("models.embedder")
    own = []
    for role in () if exact else ("embedder", "challenger"):
        key = profile.get("models." + role)
        if key and key not in [k for k, _r in own]:
            own.append((key, role))
    known = [k for k, m in tiers.models().items() if m["kind"] == "embedder" and k not in dict(own)]
    known.sort(key=lambda k: (tiers.index_peak_gib(k) is None, tiers.index_peak_gib(k) or 0, k))
    rows, said = [], set()
    for key, role in own + [(k, None) for k in known]:
        f = check(key, total_bytes, free_gib)
        say = [[t for t in p if t not in said] for p in _paragraphs(f)] if role else []
        said.update(t for p in say for t in p)
        rows.append(dict(f._asdict(), role=role, name=tiers.display_name(key), say=[" ".join(p) for p in say if p]))
    return {"total_gib": tiers._gib(total_bytes), "free_gib": free_gib, "default": tiers.pick(total_bytes)["embedder"],
            "exact_only": exact, "when": when(profile), "models": rows}


def cmd_check(_a):
    """`hayfind models check`: reads the profile and this Mac's memory, and changes nothing. Always exit 0."""
    from hayfind.cli import term_text
    out = report(config.load(), tiers.memsize_bytes(), tiers.free_gib())
    if out["total_gib"] is None:
        print(TEXT_NO_MEMORY)
    else:
        print(TEXT_MAC % gb(out["total_gib"])
              + (TEXT_FREE % gb(out["free_gib"]) if out["free_gib"] is not None else "") + ".")
    if out["exact_only"]:
        print(TEXT_EXACT)
    print()
    wide = max(len(m["model"]) for m in out["models"])
    for m in out["models"]:
        cells = [(m["verdict"] or (NOT_MEASURED if m["why"] == NOT_MEASURED else "")).ljust(len(NOT_MEASURED))]
        if m["floor_gib"] is not None:
            cells.append(TEXT_NEEDS % gb(m["floor_gib"]))
        if m["role"]:
            cells.append("(%s)" % TEXT_ROLES[m["role"]])
        print(term_text("  %s  %s" % (m["model"].ljust(wide), "  ".join(cells))).rstrip())
    said = [s for m in out["models"] for s in m["say"]]
    if said:
        print()
        print("\n".join(said))
    return 0
