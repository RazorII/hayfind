"""The real models, end to end: the installed hayfind on its tier's pinned models, over an invented corpus.

Run only by scripts/models-local.sh, which installs a release's wheel into a sealed throwaway home, sets it up on
one tier with that tier's pinned models, and runs this file twice: as it is, and again with the network denied.
It names the installed command and the home in HAYFIND_MODELS_BIN, HAYFIND_MODELS_HOME, HAYFIND_MODELS_CORPUS,
HAYFIND_MODELS_TIER and HAYFIND_MODELS_WHEEL; without them every test fails, naming the script. tests/conftest.py
never loads here (the script passes --noconftest), so nothing replaces HOME or the models.

Every test drives only $HAYFIND_MODELS_BIN, by subprocess (never a `hayfind` found on PATH), and reads only the
test home. Before it writes or runs anything, the module's fixture refuses (every test then fails) unless the
command, HOME, HAYFIND_HOME, HAYFIND_PROFILE and the corpus all lie in HAYFIND_MODELS_HOME, which holds the
script's marker and isn't the account's home folder, and HOME isn't the account's home folder either.

The corpus is the short invented texts below, written into the test home's corpus folder at test time; no fixture
file is committed. Each run of this file writes one note of its own, so the run's embed always has a text to embed
and its memory record is this run's.

The limits are generous on purpose: they catch a model that doesn't load, a hang or a search that waits for an
embed to finish, not a slow Mac.

Python 3.9 and later, standard library and pytest only.
"""
from __future__ import annotations

import json
import os
import pwd
import random
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.models

ENV_VARS = ("HAYFIND_MODELS_BIN", "HAYFIND_MODELS_HOME", "HAYFIND_MODELS_CORPUS", "HAYFIND_MODELS_TIER",
            "HAYFIND_MODELS_WHEEL")
COLD_LIMIT_S = 180.0       # a search with no server up: start it, load the embedder, answer
WARM_LIMIT_S = 30.0        # the next search, the model loaded
YIELD_LIMIT_S = 240.0      # a search while an embed holds the GPU: the embed yields, the server loads and answers
HOLD_WAIT_S = 1800.0       # how long the yield test waits for its embed to hold the GPU (another hayfind may)
GPU_FREE_S = 1800          # how long a timed step waits for the GPU lock to be free first
EMBED_TRIES = 6            # embed runs before the corpus must be complete (a yield or a busy lock ends a run)
YIELD_DOCS = 800           # filler documents, so the embed is still running when the search asks

# The corpus: short invented texts on unrelated everyday subjects.
DOCS = {
    "sourdough-starter.txt": "Feed the starter twice a day with equal weights of flour and water. Once it doubles "
                             "within six hours and smells mildly sour, it is ready to leaven a dough.",
    "bicycle-puncture.txt": "Lever the tyre off the rim, pull out the inner tube and pump a little air into it. Hold it "
                            "under water and watch for bubbles to find the hole, then roughen the rubber and press a "
                            "patch over it.",
    "succulent-care.txt": "Succulents store moisture in their thick leaves, so soak the soil only once it has dried out "
                          "completely, and empty the saucer so the roots never sit in a puddle.",
    "invoice-keeping.txt": "Keep invoices for deductible purchases for seven years, scanned or on paper, together with "
                           "the bank statement that shows each payment.",
    "kettle-descaling.txt": "Fill the kettle halfway with equal parts white vinegar and water, bring it to the boil, "
                            "leave it for an hour, then rinse it out several times until the smell is gone.",
    "running-shoes.txt": "Replace trainers after roughly eight hundred kilometres: once the midsole foam is compressed "
                         "it stops absorbing impact, and knees and shins start to ache.",
    "passphrases.txt": "A passphrase of four or five unrelated words is easier to remember and harder to guess than a "
                       "short string of symbols.",
    "eastward-flights.txt": "After flying east, get bright daylight in the morning and avoid it in the evening; shifting "
                            "meals and sleep by an hour a day helps the body clock catch up.",
    "brush-cleaning.txt": "Clean brushes used with oil paint in mineral spirits, then wash them in warm soapy water and "
                          "hang them bristles down to dry.",
    "compost-heap.txt": "Mix green kitchen scraps with brown material such as dry leaves or cardboard, turn the heap "
                        "every couple of weeks, and keep it as damp as a wrung-out sponge.",
    "new-strings.txt": "Tune each string to pitch, stretch it gently along its length and tune again; repeat three or "
                       "four times so fresh strings hold their tuning.",
    "puppy-walks.txt": "Puppies need short, frequent outings: five minutes on the lead per month of age, twice a day, "
                       "until their bones stop growing.",
    "tent-pitching.txt": "Pitch the shelter with its narrow end into the wind, peg the corners first at forty-five "
                         "degrees, then tension the guy lines evenly.",
    "jump-leads.txt": "Connect red to the flat battery's positive terminal, then to the donor's positive; black to the "
                      "donor's negative, and last to bare metal on the stalled engine block.",
    "rice-pot.txt": "Rinse the grains until the water runs clear, use one and a quarter cups of water per cup, simmer "
                    "covered for fifteen minutes and let it rest off the heat.",
    "planning-session.txt": "Agenda for the planning session: the quarterly budget review moves to Thursday, and the "
                            "shared calendar gets a new colour for site visits.",
    "squash-soup.txt": "Roast the squash with a pinch of smoked paprika before blending it into the stock, and finish "
                       "each bowl with a swirl of cream.",
}
# Known-item questions, each worded without the words of its document as the index holds it, path included
# (test_known_items checks that first).
KNOWN_ITEMS = (
    ("How do I repair a deflated cycle wheel?", "bicycle-puncture.txt"),
    ("How often should cactus-like greenery get a drink?", "succulent-care.txt"),
    ("How long must I hold on to proof of business expenses?", "invoice-keeping.txt"),
    ("How do I get chalky crust out of my tea heater?", "kettle-descaling.txt"),
    ("When should I retire my jogging footwear?", "running-shoes.txt"),
    ("How do I make rotting leftovers become fertile earth?", "compost-heap.txt"),
    ("In what order do the clamps go on when reviving a car that won't start?", "jump-leads.txt"),
    ("How do I steam a fluffy batch of basmati?", "rice-pot.txt"),
)
PHRASES = (('"quarterly budget review"', "planning-session.txt"), ('"pinch of smoked paprika"', "squash-soup.txt"))
NOT_A_PHRASE = '"smoked pinch of paprika"'     # the same words in an order no document holds
SUBFOLDER = "notes"
RUN_NOTE = "run-note.txt"
MARKER = ".models-gate.json"   # what scripts/models-local.sh leaves in each test home it makes
FILLER_WORDS = ("amber", "grey", "teal", "ochre", "violet", "slate", "ivory", "olive", "coral", "umber")


class Done(object):
    def __init__(self, rc, out, err, took):
        self.rc, self.out, self.err, self.took = rc, out, err, took

    def json(self):
        try:
            return json.loads(self.out)
        except ValueError:
            pytest.fail("not JSON (exit %s): %s / %s" % (self.rc, self.out[-500:], self.err[-500:]), pytrace=False)

    def tail(self):
        return "exit %s; %s" % (self.rc, (self.err or self.out)[-1500:])


class Gate(object):
    """The installed command in its test home, and the wheel it came from."""

    def __init__(self, env):
        self.env = env
        self.bin = env["HAYFIND_MODELS_BIN"]
        self.home = Path(env["HAYFIND_MODELS_HOME"])
        self.corpus = Path(env["HAYFIND_MODELS_CORPUS"])
        self.tier = env["HAYFIND_MODELS_TIER"]
        self.state = Path(env.get("HAYFIND_HOME") or str(self.home / ".hayfind"))
        with zipfile.ZipFile(env["HAYFIND_MODELS_WHEEL"]) as z:
            names = z.namelist()
            meta = [n for n in names if re.match(r"^hayfind-[^/]+\.dist-info/METADATA$", n)]
            self.version = re.search(r"^Version: (\S+)", z.read(meta[0]).decode("utf-8"), re.M).group(1)
            self.tiers = json.loads(z.read("hayfind/tiers.json").decode("utf-8"))
        row = [t for t in self.tiers["tiers"] if t.get("name") == self.tier][0]
        self.embedder, self.reranker = row["embedder"], row.get("reranker")
        self.pin = self.tiers["models"][self.embedder]["download"]
        # a search by meaning: `full` reranks where the tier has a reranker, and is answered `fast` where it has none
        self.meaning = "full" if self.reranker else "fast"
        self.peak_gib = self.tiers["models"][self.embedder]["index_peak_gib"]

    def run(self, *args, **kw):
        t0 = time.monotonic()
        p = subprocess.run([self.bin] + [str(a) for a in args], env=self.env, cwd=str(self.home),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                           timeout=kw.get("timeout", 900))
        return Done(p.returncode, p.stdout, p.stderr, time.monotonic() - t0)

    def search(self, question, exact=False, timeout=900):
        args = ["search", "--json", "--no-log", "-k", "10"] + (["--exact"] if exact else []) + [question]
        return self.run(*args, timeout=timeout)

    def server_stop(self):
        self.run("server", "stop", timeout=120)

    def wait_free(self):
        r = self.run("gpu", "wait-free", "--timeout", GPU_FREE_S, timeout=GPU_FREE_S + 60)
        assert r.rc == 0, "the GPU lock stayed held: %s" % r.tail()

    def owner(self):
        r = self.run("gpu", "owner", timeout=60)
        try:
            return json.loads(r.out or "null")
        except ValueError:
            return None

    def collect(self, *extra):
        r = self.run("collect", "--json", *extra, timeout=1800)
        assert r.rc == 0, "collect failed: %s" % r.tail()
        return r

    def embed_all(self):
        """Embed every chunk: a run that yielded to a search or found the GPU busy is started again."""
        rcs = []
        for _ in range(EMBED_TRIES):
            self.wait_free()
            r = self.run("embed", "run", "--model", "main", "--full", "--wait-gpu", "30", timeout=7200)
            rcs.append(r.rc)
            if r.rc == 0:
                return rcs
            assert r.rc in (5, 75), "embed failed: %s" % r.tail()
        pytest.fail("embed didn't finish in %d runs (exits %s)" % (EMBED_TRIES, rcs), pytrace=False)

    def write(self, rel, text):
        p = self.corpus / rel
        p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not p.is_file() or p.read_text(encoding="utf-8") != text:
            p.write_text(text, encoding="utf-8")

    def status(self):
        r = self.run("status", "--json", timeout=300)
        assert r.rc == 0, "status failed: %s" % r.tail()
        return r.json()

    def vec_folders(self):
        return sorted((self.state / "vec").glob(self.embedder + "-*"))


def rank_of(answer, name):
    """The 1-based rank of the first result whose path ends in `name`, or None."""
    for n, r in enumerate(answer.get("results") or [], 1):
        if os.path.basename(str(r.get("path") or "")) == name:
            return n
    return None


def shared_words(a, b):
    """The words of four letters or more that a and b share, matched on their first five letters."""
    wa = set(re.findall(r"[a-z]{4,}", a.lower()))
    wb = set(re.findall(r"[a-z]{4,}", b.lower()))
    return sorted(w for w in wa if any(w[:5] == x[:5] for x in wb))


def indexed_text(name):
    """The document as the index holds it: the files reader puts "File: <path in the root>" above each chunk."""
    return "File: %s/%s\n%s" % (SUBFOLDER, name, DOCS[name])


def filler(n, seed):
    """An invented ledger page, about 2,400 characters: nothing any question here asks about."""
    rnd = random.Random(seed)
    lines = []
    while sum(len(x) + 1 for x in lines) < 2400:
        lines.append("Ledger page %d, line %d: bin %s%d counted %d %s units and %d %s units; checked %d times."
                     % (n, len(lines) + 1, rnd.choice("BCDFGHKM"), rnd.randint(10, 99), rnd.randint(1, 900),
                        rnd.choice(FILLER_WORDS), rnd.randint(1, 900), rnd.choice(FILLER_WORDS), rnd.randint(1, 9)))
    return "\n".join(lines) + "\n"


def _inside(path, folder):
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def not_a_test_home(env):
    """Why env doesn't name a test home scripts/models-local.sh made, or None: HAYFIND_MODELS_HOME holds the
    script's marker and isn't the account's home folder nor holds it, HOME isn't the account's home folder, and
    the command, HOME, the state folder, the profile and the corpus all lie in it, as their links resolve."""
    home = os.path.realpath(env["HAYFIND_MODELS_HOME"])
    account = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    if home == os.sep or _inside(account, home):
        return "HAYFIND_MODELS_HOME (%s) is the account's home folder or holds it" % env["HAYFIND_MODELS_HOME"]
    for var in ("HAYFIND_MODELS_BIN", "HOME", "HAYFIND_HOME", "HAYFIND_PROFILE", "HAYFIND_MODELS_CORPUS"):
        if not env.get(var):
            return "%s is unset" % var
        if not _inside(os.path.realpath(env[var]), home):
            return "%s (%s) isn't in HAYFIND_MODELS_HOME (%s)" % (var, env[var], env["HAYFIND_MODELS_HOME"])
    if os.path.realpath(env["HOME"]) == account:
        return "HOME is the account's home folder"
    try:
        with open(os.path.join(home, MARKER), encoding="utf-8") as f:
            made_by = json.load(f).get("made_by")
    except (OSError, ValueError, AttributeError):
        made_by = None
    if made_by != "scripts/models-local.sh":
        return "HAYFIND_MODELS_HOME holds no %s of scripts/models-local.sh" % MARKER
    return None


@pytest.fixture(scope="module")
def gate():
    missing = [v for v in ENV_VARS if not os.environ.get(v)]
    if missing:
        pytest.fail("run these tests with scripts/models-local.sh, which installs a release into a test home and "
                    "names it (%s unset)" % ", ".join(missing), pytrace=False)
    why = not_a_test_home(os.environ)        # before anything is written or run
    if why:
        pytest.fail("refused, nothing written or run: %s. Run these tests with scripts/models-local.sh, which "
                    "makes the test home they drive" % why, pytrace=False)
    g = Gate(dict(os.environ))
    for name, text in DOCS.items():
        g.write(os.path.join(SUBFOLDER, name), text + "\n")
    g.write(RUN_NOTE, "This note marks one run of the release check: %d.\n" % time.time_ns())
    g.server_stop()
    g.collected = g.collect()
    g.embed_started = time.time()
    g.embed_rcs = g.embed_all()
    yield g
    g.server_stop()


def test_the_version_is_the_wheels_and_the_command_lives_in_the_test_home(gate):
    home = os.path.realpath(str(gate.home))
    assert os.path.realpath(gate.bin).startswith(home + os.sep), "the command resolves outside the test home"
    r = gate.run("--version", timeout=120)
    assert r.rc == 0, r.tail()
    assert r.out.strip() == "hayfind %s" % gate.version


def test_doctor_has_no_fail_and_its_reader_and_model_checks_are_ok(gate):
    r = gate.run("doctor", "--json", timeout=600)
    rows = {row["id"]: row for row in r.json()["checks"]}
    assert r.rc == 0, r.tail()
    assert [i for i, row in rows.items() if row["level"] == "fail"] == []
    assert rows["reader.file"]["level"] == "ok", rows["reader.file"]
    assert rows["gpu_lock"]["level"] == "ok", rows["gpu_lock"]
    shown = gate.run("models", "show", "--json", timeout=120).json()
    assert shown["main"] == gate.embedder and shown["reranker"] == gate.reranker
    assert not shown["exact_only"] and shown["warnings"] == []


def test_the_corpus_collects_and_embeds_on_the_pinned_revision(gate):
    assert gate.embed_rcs[-1] == 0
    st = gate.status()
    live = sum(n for state, n in st["index"]["documents"].get("file", {}).items() if state == "live")
    assert live >= len(DOCS) + 1, st["index"]["documents"]
    cov = st["vectors"]["main"]["coverage"]
    assert cov["missing"] == 0 and cov["covered"] >= len(DOCS) + 1, cov
    locks = [json.loads((f / "model.json").read_text(encoding="utf-8")) for f in gate.vec_folders()
             if (f / "model.json").is_file()]
    assert locks, "no vector folder for %s" % gate.embedder
    assert {(x["model"], x["revision"]) for x in locks} == {(gate.pin["repo"], gate.pin["revision"])}


def test_known_items_rank_in_the_top_three(gate):
    for question, name in KNOWN_ITEMS:
        assert shared_words(question, indexed_text(name)) == [], "the question shares words with %s" % name
    misses = []
    for question, name in KNOWN_ITEMS:
        r = gate.search(question)
        a = r.json()
        assert r.rc == 0 and a.get("mode_used") == gate.meaning, r.tail()
        n = rank_of(a, name)
        if n is None or n > 3:
            misses.append("%s: %s at rank %s" % (question, name, n))
    assert misses == []


def test_exact_search_finds_quoted_phrases(gate):
    for phrase, name in PHRASES:
        r = gate.search(phrase, exact=True)
        a = r.json()
        assert r.rc == 0 and a.get("mode_used") == "exact", r.tail()
        assert rank_of(a, name) == 1, (phrase, [x.get("path") for x in a.get("results") or []])
    r = gate.search(NOT_A_PHRASE, exact=True)
    assert rank_of(r.json(), "squash-soup.txt") is None, "a phrase matched words in another order"


def test_a_cold_and_a_warm_search_finish_in_time(gate):
    gate.server_stop()
    gate.wait_free()
    cold = gate.search(KNOWN_ITEMS[0][0], timeout=COLD_LIMIT_S + 120)
    warm = gate.search(KNOWN_ITEMS[1][0], timeout=WARM_LIMIT_S + 120)
    for r in (cold, warm):
        assert r.rc == 0 and r.json().get("mode_used") == gate.meaning, r.tail()
    assert cold.took <= COLD_LIMIT_S, "the cold search took %.1f s" % cold.took
    assert warm.took <= WARM_LIMIT_S, "the warm search took %.1f s" % warm.took


def test_the_embeds_peak_memory_stays_under_the_tiers_figure(gate):
    peaks = []
    for f in gate.vec_folders():
        for p in f.glob("perf-*.json"):
            if p.stat().st_mtime >= gate.embed_started - 1:
                peaks.append(json.loads(p.read_text(encoding="utf-8")).get("peak_footprint_mb"))
    assert peaks and all(isinstance(x, (int, float)) for x in peaks), "no memory record from this run's embed"
    assert max(peaks) <= gate.peak_gib * 1024, "the embed peaked at %d MiB, over the tier's %.1f GiB" % (
        max(peaks), gate.peak_gib)


def _holds_gpu(owner, pid):
    """The embed started as `pid` holds the GPU lock: the command execs the venv's Python in place, so the lock
    records that same pid. (No /bin/ps: it is setuid, and can't run in the network-denied pass's sandbox.)"""
    return bool(owner) and owner.get("role") == "embed" and owner.get("pid") == pid


def test_a_search_during_an_embed_is_answered_within_the_limit(gate):
    batch = "load-%d" % os.getpid()
    for n in range(YIELD_DOCS):
        gate.write(os.path.join(batch, "page-%04d.txt" % n), filler(n, "%s-%d" % (batch, n)))
    try:
        gate.collect()
        gate.server_stop()
        gate.wait_free()
        log = open(str(gate.home / "tmp" / ("embed-%s.log" % batch)), "w", encoding="utf-8")
        p = subprocess.Popen([gate.bin, "embed", "run", "--model", "main", "--wait-gpu", "30"], env=gate.env,
                             cwd=str(gate.home), stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + HOLD_WAIT_S
            while not _holds_gpu(gate.owner(), p.pid):
                assert p.poll() is None, "the embed ended (exit %s) before it held the GPU" % p.returncode
                assert time.monotonic() < deadline, "the embed never held the GPU"
                time.sleep(0.2)
            r = gate.search(KNOWN_ITEMS[2][0], timeout=YIELD_LIMIT_S + 120)
            rc = p.wait(timeout=900)
        finally:
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=120)
            log.close()
        assert rc == 75, "the embed exited %s, not 75: it didn't yield to the search (a faster Mac than %d " \
                         "filler pages allow for?)" % (rc, YIELD_DOCS)
        assert r.rc == 0 and r.json().get("mode_used") == gate.meaning, r.tail()
        assert r.took <= YIELD_LIMIT_S, "the search during the embed took %.1f s" % r.took
    finally:
        shutil.rmtree(str(gate.corpus / batch), ignore_errors=True)
        gate.server_stop()
        gate.collect("--allow-deletes")
