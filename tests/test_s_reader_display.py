"""test_s_reader_display.py: how a plug-in reader's source is listed, shown and redacted, from its own spec
(docs/contracts.md 2.1: listed_after, plural, id_prefix, describe, withheld_title, card_exempt_keys), and the
core naming no source it doesn't ship.

The example reader that sets all six fields is _reader_plugin.TALLY: listed right after the files (in names, the
scope a search logs, the command line's default sources, code_order and the report's panels, whose built-ins keep
the order the report has always shown them in), its report panel titled by its plural, the answers of a search
counted by its doc ids' prefix, its text line from describe (the generic line when describe raises, one line
whatever it answers), a withheld document titled with its file's name, and a line that starts with one of its
exempt keys left alone by the card-number rule in its own documents only. A reader that sets none of them (the
contract's example, textdir) is listed, shown and redacted as before, and the answers found in it count as
"other", as they did. A listed_after naming a built-in that isn't installed keeps that built-in's place; a loop
of listed_after takes its first reader's place in run order; a doc id prefix two readers share counts as "other".

The hygiene check reads the package's source: no string literal equals, and no string or comment names as a
word, a source no built-in reader declares (schema.SCHEMA_V1, the version 1 table's CHECK list, aside).

    scripts/run-tests.sh test_s_reader_display
"""
from __future__ import annotations

import ast
import io
import json
import os
import re
import shutil
import tokenize
import types
import unittest
from pathlib import Path
from unittest import mock

import test_s_reader_specs as RS            # noqa: E402  (its Home, doc() and golden; sets the env up)
from test_s_reader_specs import C, R, S    # noqa: E402
from _harness import PKG                    # noqa: E402
from hayfind import client                 # noqa: E402
from hayfind import cmd_search             # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind import report                 # noqa: E402
from hayfind import report_pdf             # noqa: E402
from hayfind import schema                 # noqa: E402
import _owner                              # noqa: E402
import _reader_plugin as PL                # noqa: E402

CARD = "4111111111111111"                   # the published Visa test number: Luhn, a card prefix, 16 digits
BUILTINS = R.discover(plugin_paths=(), entry_points=False).names()
OWNER_SOURCES = [n for n in S.names() if n not in BUILTINS]      # the owner's readers, with the private folder


class Profile(object):
    """HAYFIND_PROFILE pointed at a copy of the given profile with these plug-in folders and reader settings,
    the registry built again from it; on the way out the given profile again (test_s_reader_specs.Profile, with
    the tally reader's folder)."""

    def __init__(self, plugin_paths=(), textdir_root=None, tally_root=None):
        self.plugin_paths, self.textdir_root, self.tally_root = list(plugin_paths), textdir_root, tally_root

    def __enter__(self):
        self.dir = RS.tmpdir("hf-rd-")
        readers = {"tally": {"root": str(self.tally_root)}} if self.tally_root is not None else None
        path = PL.write_profile(self.dir / "profile.json", self.plugin_paths, self.textdir_root, readers=readers)
        os.environ["HAYFIND_PROFILE"] = str(path)
        self.reg = S.registry(refresh=True)
        return self

    def __exit__(self, *a):
        if RS.GIVEN_PROFILE is None:
            os.environ.pop("HAYFIND_PROFILE", None)
        else:
            os.environ["HAYFIND_PROFILE"] = RS.GIVEN_PROFILE
        S.registry(refresh=True)
        shutil.rmtree(str(self.dir), ignore_errors=True)


def tally_doc(doc_id="tl:notes.tally#2", path="/srv/tallies/notes.tally", body="ticket_no: 1"):
    return RS.doc(doc_id, "tally", path, "Tally: notes.tally · 2026-11-01\n" + body,
                  {"file": "notes.tally", "line": "2"}, title="notes.tally line 2")


def plain_reader(folder, name, **fields):
    """A reader file that reads nothing, with these spec fields (values as Python source), in `folder`."""
    extra = "".join(", %s=%s" % kv for kv in sorted(fields.items()))
    return PL.write_plugin(folder, name + ".py", "from hayfind.registry import ReaderSpec\n\n\n"
                           "def scan(ctx):\n    return iter(())\n\n\n"
                           "READER = ReaderSpec(name=%r, scan=scan%s)\n" % (name, extra))


class StubRegistry(object):
    """What sources._listing asks of a registry: these readers installed, each found by its own name only."""

    def __init__(self, names):
        self.installed = list(names)

    def __contains__(self, name):
        return name in self.installed

    def resolve(self, word):
        if word in self.installed:
            return word
        raise KeyError(word)


def stub_listing(run, listed_after=None):
    """sources._listing over StubRegistry(run) and stand-in specs (name, listed_after) in that run order."""
    specs = [types.SimpleNamespace(name=n, listed_after=(listed_after or {}).get(n, "")) for n in run]
    return S._listing(StubRegistry(run), specs)


def after_file(names, *new):
    """`names` with `new` put right after "file" (the tally reader runs before any other reader listed there)."""
    out = list(names)
    at = out.index("file") + 1
    out[at:at] = list(new)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.base = RS.tmpdir("hf-rdw-")
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.tally_plugins = PL.write_plugin(self.base / "tally", "tally.py", PL.TALLY)
        self.tally_root = self.base / "tallies"
        self.tally_root.mkdir()
        (self.tally_root / "notes.tally").write_text("ticket_no: %s paid by card\n\nmemo: lent\n" % CARD,
                                                     encoding="utf-8")
        self.text_plugins, self.text_root = RS.textdir_world(self.base)

    def profile(self, *paths):
        return Profile(paths, self.text_root, self.tally_root)

# ====================================================================== listing


class TestListing(Base):
    def test_listed_right_after_the_one_it_names(self):
        before = S.names()
        with self.profile(self.tally_plugins, self.text_plugins) as p:
            self.assertEqual(p.reg.refused, [])
            names = S.names()
            self.assertEqual(names, after_file(before, "tally") + ["textdir"])
            self.assertEqual(names[names.index("file") + 1], "tally")
            self.assertEqual(cmd_search.parse_sources(None), names)          # the command line's default
            self.assertEqual(C.Scope().sources, names)                       # the scope a search logs
            self.assertEqual(S.code_order(["gone", "tally"]), names + ["gone"])
            self.assertTrue(S.covers_all(names))
            run = S.run_order(include_off=True)                              # its run order is its own (order 15)
            self.assertEqual(run.index("tally"), run.index("file") + 1)
        self.assertEqual(S.names(), before)

    def test_chains_aliases_unknown_targets_and_loops(self):
        folder = self.base / "chain"
        specs = {"alpha": ('"tally"', 70), "bravo": ('"alpha"', 60), "charlie": ('"nosuch"', 55),
                 "delta": ('"echo"', 80), "echo": ('"delta"', 75), "foxtrot": ('"files"', 5),
                 "golf": ('""', 90), "hotel": ('"delta"', 50)}
        for name, (after, order) in specs.items():
            plain_reader(folder, name, order=str(order), listed_after=after)
        with self.profile(self.tally_plugins, folder) as p:
            self.assertEqual(p.reg.refused, [])
            names = S.names()
            run = S.run_order(include_off=True)
        self.assertLess(run.index("hotel"), run.index("charlie"))
        self.assertLess(run.index("delta"), run.index("golf"))
        # file's readers in run order (foxtrot by its alias "files", tally, the owner's), each followed by its own;
        # then the built-ins and the rest in run order: the reader whose target isn't installed, the loop at its
        # first reader's place (echo, then delta, then hotel, which follows delta), and the reader that sets none.
        want = ["convo", "page", "file", "foxtrot", "tally", "alpha", "bravo"] + OWNER_SOURCES \
            + ["note", "reminder", "charlie", "echo", "delta", "hotel", "golf"]
        self.assertEqual(names, want)

    def test_a_builtin_that_isnt_installed_keeps_its_place(self):
        """A reader listed after a built-in the registry doesn't hold sits where that built-in would be, as the
        core's fixed list had it; one listed after a plug-in that isn't installed is listed with the rest."""
        run = ["convo", "page", "note", "reminder", "alpha", "bravo", "charlie", "delta"]
        after = {"alpha": "file", "bravo": "alpha", "charlie": "gone", "delta": "reminder"}
        self.assertEqual(stub_listing(run, after),
                         ["convo", "page", "alpha", "bravo", "note", "reminder", "delta", "charlie"])
        whole = ["convo", "file"] + run[1:]
        self.assertEqual(stub_listing(whole, after),
                         ["convo", "page", "file", "alpha", "bravo", "note", "reminder", "delta", "charlie"])
        self.assertEqual(stub_listing(["page", "x", "y", "z"], {"x": "y", "y": "x"}), ["page", "x", "y", "z"])
        self.assertEqual(stub_listing(["page", "z", "y", "x"], {"x": "y", "y": "x"}), ["page", "z", "y", "x"])
        self.assertEqual(stub_listing(["page", "w"], {"w": "w"}), ["page", "w"])

    def test_a_reader_that_sets_none_is_listed_after_the_builtins(self):
        before = S.names()
        with self.profile(self.text_plugins):
            self.assertEqual(S.names(), before + ["textdir"])

# ====================================================================== the report


def panel_order(names):
    """`names` (a listing) with the built-ins in the report's panel order, each run of readers listed after one
    of them kept right after it: what the report's panels follow."""
    builtin = [s for s, _ in report_pdf.SOURCE_LABELS]
    runs, lead = {}, None
    for n in names:
        if n in builtin:
            lead = n
        runs.setdefault(lead, []).append(n)
    return runs.pop(None, []) + [n for b in builtin for n in runs.get(b, ())]


class TestReport(Base):
    def test_panels_use_the_plural(self):
        with self.profile(self.tally_plugins, self.text_plugins):
            names = S.names()
            panels = report_pdf.source_panels([{"src": "gone"}, {"src": "tally"}])
            titles = dict(report_pdf.SOURCE_LABELS)
            want = [(s, titles.get(s) or S.spec(s).plural or S.label(s)) for s in panel_order(names)]
            self.assertEqual(panels, want + [("gone", "gone")])
            self.assertIn(("textdir", "Text"), panels)                       # no plural: its label
            self.assertEqual(panels[-2], ("textdir", "Text"))                # sets no listed_after: after the rest

    def test_panels_follow_listed_after(self):
        """The report's panels keep the built-ins' order (Conversations, Files, Web pages, Notes, Reminders) and
        put a reader listed after a source right after that source's panel, as every listing does: the tally
        reader right after Files, a reader listed after it right after its panel, one listed after the web pages
        right after theirs, one listed after a built-in that isn't installed at that built-in's place, and one
        that sets none after the built-ins'."""
        folder = self.base / "panels"
        plain_reader(folder, "alpha", order="70", listed_after='"tally"', plural='"Alphas"')
        plain_reader(folder, "kilo", order="72", listed_after='"page"')
        plain_reader(folder, "lima", order="74", listed_after='"reminder"')
        builtin = [s for s, _ in report_pdf.SOURCE_LABELS]
        with self.profile(self.tally_plugins, self.text_plugins, folder) as p:
            self.assertEqual(p.reg.refused, [])
            got = [s for s, _ in report_pdf.source_panels()]
            names = S.names()
            titles = dict(report_pdf.source_panels())
        mine = [s for s in got if s not in OWNER_SOURCES]
        self.assertEqual(mine, ["convo", "file", "tally", "alpha", "page", "kilo", "note", "reminder", "lima",
                                "textdir"])
        self.assertEqual(got, panel_order(names))
        self.assertEqual(got.index("tally"), got.index("file") + 1)
        self.assertEqual(names.index("kilo"), names.index("page") + 1)       # the listing has them there too
        self.assertEqual([titles[s] for s in ("tally", "alpha", "kilo")], ["Tallies", "Alphas", "kilo"])  # no label
        # without the files reader its readers keep the place its panel had, and the built-ins keep their order
        run = ["convo", "page", "note", "reminder", "tally", "alpha", "kilo", "textdir"]
        after = {"tally": "file", "alpha": "tally", "kilo": "page"}
        specs = [types.SimpleNamespace(name=n, listed_after=after.get(n, "")) for n in run]
        self.assertEqual(S._listing(StubRegistry(run), specs, builtin),
                         ["convo", "tally", "alpha", "page", "kilo", "note", "reminder", "textdir"])
        self.assertEqual(S._listing(StubRegistry(run), specs),
                         ["convo", "page", "kilo", "tally", "alpha", "note", "reminder", "textdir"])
        # with no plug-in, the report's own five in their order
        self.assertEqual([s for s in report_pdf.source_panels() if s[0] not in OWNER_SOURCES],
                         [p for p in report_pdf.SOURCE_LABELS if p[0] in S.names()])

    def test_answer_sources_by_id_prefix(self):
        self.assertEqual(report.answer_source("tl:notes.tally#2"), "other")   # not installed
        with self.profile(self.tally_plugins, self.text_plugins):
            for doc_id, src in (("tl:notes.tally#2", "tally"), ("textdir:x.txt", "other"),   # sets none: as before
                                ("rem:abcd1234:1", "reminder"), ("convo:x", "convo"), ("file:a.md", "file"),
                                ("page:https://example.com/", "page"), ("note:N", "note"),
                                ("tally:notes.tally#2", "other"), ("nosuch:1", "other"), ("", "other")):
                self.assertEqual(report.answer_source(doc_id), src, doc_id)

    def test_a_prefix_two_readers_share_counts_as_other(self):
        folder = self.base / "prefixes"
        plain_reader(folder, "ipa", id_prefix='"rem"')          # a built-in's prefix: still the built-in's
        plain_reader(folder, "ipb", id_prefix='"ipc"')          # the name of a reader that sets none
        plain_reader(folder, "ipc")
        plain_reader(folder, "ipd", id_prefix='"dd"')           # two readers' id_prefix
        plain_reader(folder, "ipe", id_prefix='"dd"')
        plain_reader(folder, "ipf", id_prefix='"ff"')           # its own
        plain_reader(folder, "ipg", id_prefix='"ipg"')          # its own name, set
        with self.profile(folder) as p:
            self.assertEqual(p.reg.refused, [])
            got = {k: report.answer_source(k + ":1") for k in ("rem", "ipa", "ipb", "ipc", "dd", "ff", "ipf", "ipg")}
        self.assertEqual(got, {"rem": "reminder", "ipa": "other", "ipb": "other", "ipc": "other", "dd": "other",
                               "ff": "ipf", "ipf": "other", "ipg": "ipg"})

# ====================================================================== the command line's text


class TestDescribe(Base):
    RESULT = {"rank": 1, "doc_id": "tl:notes.tally#2", "source": "tally", "title": "notes.tally line 2",
              "date": "2026-11-01", "snippet": "memo: lent", "tally": {"file": "notes.tally", "line": "2"}}

    def test_its_describe_and_the_fallback(self):
        r = dict(self.RESULT)
        bare = {k: v for k, v in r.items() if k != "tally"}
        generic = client.describe(r)
        self.assertEqual(generic, "notes.tally line 2 · notes.tally · 2")   # not installed: the generic line
        with self.profile(self.tally_plugins):
            self.assertEqual(client.describe(r), "notes.tally · line 2")
            self.assertEqual(client.describe(bare), "notes.tally line 2")    # describe raised: the generic line
            out = client.format_results({"query": "lent", "mode_used": "exact", "results": [r]})
            self.assertIn("1. tally     2026-11-01  notes.tally · line 2", out.splitlines())

    def test_a_describe_that_answers_no_string_is_not_used(self):
        folder = PL.write_plugin(self.base / "odd", "odd.py", "from hayfind.registry import ReaderSpec\n\n\n"
                                 "def scan(ctx):\n    return iter(())\n\n\n"
                                 "READER = ReaderSpec(name=\"odd\", scan=scan, describe=lambda r: 42)\n")
        with self.profile(folder):
            self.assertEqual(client.describe({"source": "odd", "title": "T", "doc_id": "odd:1"}), "T")

    def test_a_describe_that_exits_or_breaks_lines(self):
        """SystemExit from a reader's describe is a failure like any other (the generic line), and every line
        break in what it answers (each one str.splitlines knows) becomes a space."""
        folder = self.base / "odd2"
        plain_reader(folder, "quits", describe="lambda r: __import__('sys').exit(3)")
        plain_reader(folder, "breaks", describe="lambda r: 'a' + chr(10) + 'b' + chr(13) + chr(10) + 'c'"
                                                " + chr(0x2028) + 'd' + chr(0x85) + 'e' + chr(12)")
        with self.profile(folder):
            self.assertEqual(client.describe({"source": "quits", "title": "T", "doc_id": "quits:1"}), "T")
            r = {"rank": 1, "source": "breaks", "title": "T", "doc_id": "breaks:1", "date": "2026-11-01"}
            self.assertEqual(client.describe(r), "a b c d e")
            out = client.format_results({"query": "q", "mode_used": "exact", "results": [r]})
        self.assertEqual(out.splitlines()[1:], ["1. breaks    2026-11-01  a b c d e"])

# ====================================================================== redaction


class TestRedaction(Base):
    def test_a_withheld_document_shows_its_file_name(self):
        with self.profile(self.tally_plugins, self.text_plugins):
            self.assertEqual(X._withheld(tally_doc()).title, "Tally notes.tally")
            self.assertEqual(X._withheld(tally_doc(path="")).title, "Tally notes.ta")  # no path: the id's tail
            text = RS.doc("textdir:garden/festival.txt", "textdir", "/t/garden/festival.txt", "Text: x\ny",
                          {"folder": "garden"})
            self.assertEqual(X._withheld(text).title, "Text garden/f")                 # "id": the tail, cut
            plan = RS.doc("file:notes/plan.md", "file", "notes/plan.md", "File: notes/plan.md\nbody")
            self.assertEqual(X._withheld(plan).title, "File plan.md")                  # the files reader's "path"
            self.assertEqual(X.withheld_line(tally_doc()), "Tally · tl:notes.tally#2 [chunk withheld: secret scan]")

    def test_redact_cards_takes_the_exempt_keys(self):
        line = "ticket_no: %s paid by card" % CARD
        self.assertEqual(X.redact_cards(line, ("ticket_no",)), (line, 0))
        self.assertEqual(X.redact_cards("  Ticket_No : %s card" % CARD, ("ticket_no",))[1], 0)   # any case, spaces
        self.assertEqual(X.redact_cards(line)[1], 1)
        self.assertEqual(X.redact_cards(line, ("batch",))[1], 1)
        self.assertEqual(X.redact_cards("memo: ticket_no: card %s" % CARD, ("ticket_no",))[1], 1)  # not at the start
        self.assertEqual(X.redact_cards("axb: card %s" % CARD, ("a.b",))[1], 1)        # a key is matched as written
        self.assertEqual(X.redact_cards("a.b: card %s" % CARD, ("a.b",))[1], 0)
        both = "ticket_no: card %s\nnote: card %s" % (CARD, CARD)
        out, n = X.redact_cards(both, ("ticket_no",))
        self.assertEqual((out, n), ("ticket_no: card %s\nnote: card [redacted: card-number]" % CARD, 1))

    def test_exempt_lines_only_in_its_own_documents(self):
        body = "ticket_no: %s paid by card\nmemo: card %s" % (CARD, CARD)

        def passthrough(items, *a, **k):                 # the secret scan finds nothing: only the card rule acts
            return {key: (text, 0, []) for key, text in items}
        with self.profile(self.tally_plugins, self.text_plugins), \
                mock.patch.object(X, "scan_and_redact", passthrough):
            docs = [tally_doc(body=body),
                    RS.doc("file:notes/plan.md", "file", "notes/plan.md", "File: notes/plan.md\n" + body),
                    RS.doc("textdir:a.txt", "textdir", "/t/a.txt", "Text: a.txt\n" + body, {"folder": "t"})]
            kept, stats = X.redact_docs(docs, self.base)
        texts = {d.source: d.chunks[0].text for d in kept}
        self.assertIn("ticket_no: %s paid by card" % CARD, texts["tally"])
        self.assertIn("memo: card [redacted: card-number]", texts["tally"])
        for src in ("file", "textdir"):
            self.assertNotIn(CARD, texts[src], src)
            self.assertEqual(texts[src].count("[redacted: card-number]"), 2, src)
        self.assertEqual({d.source: d.chunks[0].redactions for d in kept}, {"tally": 1, "file": 2, "textdir": 2})
        self.assertEqual(stats["redactions." + X.CARD_RULE], 5)

# ====================================================================== the owner's reader, as the core had it


@_owner.needs_owner
class TestTheOwnersSourceUnchanged(unittest.TestCase):
    """The owner's purchase reader (a plug-in) declares what the package's tables said of it before: listed
    right after the files, its panel "Purchases" right after the Files panel (the report's panels follow
    listed_after too, where the package's report had it last), its answers by "row:", its text line, a withheld
    row titled with its file's name, and its id columns exempt from the card rule. Each is compared with what the
    package's own code gave before (rebuilt here from that code's rules)."""

    ROW = {"rank": 1, "doc_id": "row:shop/l.csv#1-1", "source": "purchase", "title": "desk lamp, brass, 40 cm",
           "date": "2026-08-14", "path": "Records/a/b/shop/l.csv", "row": {"file": "Records/a/b/shop/l.csv",
                                                                            "key": "1-1", "store": "Shop A"}}

    def test_listing_panel_and_answers(self):
        self.assertEqual(S.names(), ["convo", "page", "file", "purchase", "note", "reminder"])
        self.assertEqual(report_pdf.source_panels(),
                         [("convo", "Conversations"), ("file", "Files"), ("purchase", "Purchases"),
                          ("page", "Web pages"), ("note", "Notes"), ("reminder", "Reminders")])
        self.assertEqual(report.answer_source("row:shop/l.csv#1-1"), "purchase")
        # with the files reader missing too, the purchase source sits where the core's fixed list had it
        installed = [n for n in S.names() if n != "file"]
        specs = [S.spec(n) for n in S.run_order(include_off=True) if n != "file"]
        self.assertEqual(S._listing(StubRegistry(installed), specs), ["convo", "page", "purchase", "note", "reminder"])

    def test_text_line(self):
        r = self.ROW
        title = client._one_line(r["title"], 90)
        before = " · ".join(x for x in (r["row"]["store"], title, client._short(r["row"]["file"])) if x)
        self.assertEqual(client.describe(r), before)
        self.assertEqual(before, "Shop A · desk lamp, brass, 40 cm · Records/a/…/l.csv")

    def test_withheld_title_and_card_exemption(self):
        d = RS.doc("row:shop/l.csv#1-1", "purchase", "Records/shop/l.csv",
                   "Purchase: Shop A · 2026-08-14\nitem: desk lamp",
                   {"store": "Shop A", "file": "Records/shop/l.csv", "row_key": "1-1"})
        self.assertEqual(X._withheld(d).title, "Purchase l.csv")
        ids = _owner.plugin("purchase_rows").ID_COLUMNS                # the plug-in's id columns, as the core had them
        id_line = re.compile(r"\s*(?:%s)\s*:" % "|".join(ids), re.I)    # the core's rule before the split
        text = "%s: %s\n %s : %s card\npayment: Visa card %s\n%s: %s card" % (ids[0], CARD, ids[1].upper(), CARD,
                                                                              CARD, ids[-1], CARD)
        hits = [m for m in re.finditer(CARD, text)]
        before = [m.start() for m in hits if not id_line.match(text, text.rfind("\n", 0, m.start()) + 1)]
        spec = S.spec("purchase")
        out, n = X.redact_cards(text, spec.card_exempt_keys)
        self.assertEqual((n, len(before)), (1, 1))
        self.assertEqual(out, text[:before[0]] + "[redacted: card-number]" + text[before[0] + len(CARD):])

# ====================================================================== the core names only its own sources


def _forbidden():
    """The sources no built-in reader declares: those of the golden tables (the six readers before the split)
    and of a version 1 index, the tests' plug-in readers, and the owner's readers where the private folder is."""
    with open(str(RS.GOLDEN), encoding="utf-8") as f:
        golden = RS.plain(json.load(f)["tables"]["SOURCES"]["value"])
    return sorted((set(golden) | set(schema.seed_names()) | {"textdir", "tally"} | set(OWNER_SOURCES))
                  - set(BUILTINS))


def _texts(path):
    """[(line, kind, text)]: every string literal (but SCHEMA_V1's) and every comment of a module."""
    src = path.read_text(encoding="utf-8")
    out, skip = [], set()
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SCHEMA_V1" for t in node.targets):
            skip.add(id(node.value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            out.append((node.lineno, "string", node.value))
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            out.append((tok.start[0], "comment", tok.string))
    return out


class TestTheCoreNamesOnlyItsSources(unittest.TestCase):
    def test_the_forbidden_names(self):
        self.assertIn("textdir", _forbidden())
        self.assertNotIn("file", _forbidden())
        self.assertEqual(sorted(BUILTINS), sorted(S.SOURCES))            # the tables keep the built-ins only
        self.assertGreater(len(_forbidden()), 2)                         # the golden's source too

    def test_no_literal_equals_one(self):
        bad = _forbidden()
        hits = []
        for path in sorted(PKG.rglob("*.py")):
            for line, kind, text in _texts(path):
                if kind == "string" and text in bad:
                    hits.append("%s:%d" % (path.relative_to(PKG), line))
        self.assertEqual(hits, [])

    def test_no_string_or_comment_names_one(self):
        words = re.compile(r"(?<![A-Za-z0-9_])(?:%s)(?:e?s)?(?![A-Za-z0-9_])" % "|".join(map(re.escape, _forbidden())),
                           re.I)
        hits = []
        for path in sorted(PKG.rglob("*.py")):
            for line, kind, text in _texts(path):
                if words.search(text):
                    hits.append("%s:%d %s" % (path.relative_to(PKG), line, kind))
        self.assertEqual(hits, [])

    def test_schema_v1_keeps_its_list(self):
        """migrate seeds a version 1 index's sources table with its CHECK's list, read from SCHEMA_V1."""
        m = re.search(r"CHECK\(source IN \(([^)]*)\)\)", schema.SCHEMA_V1)
        self.assertEqual(schema.seed_names(), tuple(x.strip().strip("'") for x in m.group(1).split(",")))
        self.assertTrue(set(BUILTINS) < set(schema.seed_names()))

    def test_the_result_fields_of_the_tables_are_the_builtins(self):
        reg = R.discover(plugin_paths=(), entry_points=False)
        self.assertEqual(set(S.RESULT_FIELD_ORDER), {s.result_field for s in reg.specs() if s.result_field})
        self.assertEqual({n: reg.get(n).withheld_title for n in reg.names()},
                         {n: ("path" if n == "file" else "id") for n in reg.names()})
        for n in reg.names():
            sp = reg.get(n)
            self.assertEqual((sp.listed_after, sp.plural, sp.id_prefix, sp.describe, sp.card_exempt_keys),
                             ("", "", "", None, ()), n)


if __name__ == "__main__":
    unittest.main()
