"""test_s_issue_forms.py: the issue forms ask a reporter to check what they post and take no file, a form that takes
a benchmark's result asks whether we may add it, and the issue chooser keeps blank issues and the private route for a
security problem.

    scripts/run-tests.sh test_s_issue_forms

* **A required privacy box on every form.** Each issue form in .github/ISSUE_TEMPLATE/ (1-bug.yml,
  2-search-result.yml and 3-test-report.yml, and any form added beside them) has exactly one field with the id
  ``privacy``; it is a ``checkboxes`` field, and each of its options has a label and is ``required: true``, the
  YAML boolean written bare (quoted, it is a string), so GitHub submits the form only once the reporter has ticked it.
* **Adding your result.** Each form that takes a benchmark's result file (``RESULT_FORMS``) has exactly one field with
  the id ``add``: a ``dropdown`` labelled "Adding your result", whose options are the three answers in their order
  (``ADD_ANSWERS``) and which is ``required: true``, the bare boolean, so no report comes without an answer.
* **The benchmarks in the test report.** 3-test-report.yml's "What you tried" field (the id ``tried``) offers the
  SciFact, the Belebele and the Files and PDFs benchmark (``BENCHMARK_CHOICES``), in that order and next to each other.
* **A result goes to its own form.** A page in docs/ links to each of ``RESULT_FORMS``. So do both places in SUPPORT.md:
  the table's row that names the benchmark, and its sentence under "Five tests need no files of yours at all"
  (``GUIDE_WORDS``). The test report's "Benchmark result" field (the id ``benchmark``) asks for no file: no "drag",
  "drop", "attach" or "upload" in it.
* **A form GitHub takes and a reporter can follow.** Every form has a name, a description, a title and labels, no two
  forms have one name, no two fields of a form share an id or a label, and each script a form names is in scripts/.
* **Links to the forms.** Every ``issues/new?template=<name>`` in the documents, the forms, src/ and scripts/ names a
  form that is there, and a link whose text is "<something> report" names the form of that name: "Files and PDFs
  report" can't lead to the test report.
* **No upload field.** Every field of every form is one of the five types the forms use (markdown, input,
  textarea, dropdown, checkboxes), and no line of a form names the ``upload`` type.
* **The chooser.** config.yml keeps blank issues enabled (``blank_issues_enabled: true``, the boolean written bare)
  and has a contact link to the repository's private security advisory form (``security/advisories/new``);
  SUPPORT.md, the guide the forms link to, is there.

Each rule is also run on a changed copy of a form or of config.yml, to show it fails what it is for. The files are
read as text, one field at a time, since the standard library has no YAML reader; a line this reader can't place
is a problem too, so a form can't hide a field from it. Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / ".github" / "ISSUE_TEMPLATE"
FORMS = ("1-bug.yml", "2-search-result.yml", "3-test-report.yml", "4-runner-speed.yml", "5-scifact.yml",
         "6-belebele.yml", "7-files-and-pdfs.yml")
RESULT_FORMS = ("4-runner-speed.yml", "5-scifact.yml",
                "6-belebele.yml", "7-files-and-pdfs.yml")      # the forms that take a benchmark's result file
ADD_ANSWERS = ("Add it, with my GitHub username", "Add it, without my username", "Don't add it")
BENCHMARK_CHOICES = ("the SciFact benchmark", "the Belebele benchmark",
                     "the Files and PDFs benchmark")                       # the test report's benchmarks, in order
CONFIG = TEMPLATES / "config.yml"
SUPPORT = ROOT / "SUPPORT.md"
FIELD_TYPES = ("markdown", "input", "textarea", "dropdown", "checkboxes")
ADVISORY = "/security/advisories/new"

KEY = re.compile(r"^(?P<key>[A-Za-z0-9_-]+):(?:[ ]+(?P<value>.*))?$")
TEMPLATE = re.compile(r"issues/new\?template=([^\s)\"'&#>\]]*)")
SCRIPT = re.compile(r"\bscripts/[A-Za-z0-9_.-]*[A-Za-z0-9]")
FILE_ASKED = re.compile(r"\b(?:drag|drop|attach|upload)", re.I)
# What SUPPORT.md calls each result form's benchmark: (in its table's row, in the paragraph on the five tests).
GUIDE_WORDS = {"4-runner-speed.yml": ("Ollama and Osaurus", "The runner speed test"),
               "5-scifact.yml": ("the SciFact benchmark", "The SciFact benchmark"),
               "6-belebele.yml": ("Belebele's passages", "The Belebele benchmark"),
               "7-files-and-pdfs.yml": ("the Files and PDFs set", "The Files and PDFs benchmark")}
REPORT_LINK = re.compile(r"\[([^\[\]]*)\s+report\]\([^()\s]*issues/new\?template=([^()\s&#]*)\)")
UPLOAD = re.compile(r"""^\s*(?:-\s+)?type:\s*["']?upload["']?\s*(?:#.*)?$""")


class Unreadable(ValueError):
    """A line this reader can't place in the form's structure."""


def indent(line):
    return len(line) - len(line.lstrip(" "))


def scalar(text):
    """A plain or quoted scalar's value, without a trailing comment."""
    s = text.strip()
    if len(s) > 1 and s[0] in "\"'" and s[-1] == s[0]:
        return s[1:-1]
    return re.sub(r"\s+#.*$", "", s)


def lines_of(text):
    """The lines that carry the structure: no blank lines and no comment lines."""
    return [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]


def mapping(lines):
    """A block mapping whose first key is on lines[0]: {key: (its inline value, the lines under it)}."""
    out = {}
    if not lines:
        return out
    ind = indent(lines[0])
    key = None
    for ln in lines:
        m = KEY.match(ln.strip())
        if indent(ln) == ind and m:
            key = m.group("key")
            if key in out:
                raise Unreadable("the key %r twice" % key)
            out[key] = (m.group("value") or "", [])
        elif indent(ln) > ind and key is not None:
            out[key][1].append(ln)
        else:
            raise Unreadable("a line that isn't a key of its mapping: %r" % ln.strip()[:40])
    return out


def items(lines):
    """A block list whose first item is on lines[0]: each item's lines, its dash turned into a space so that its
    first key sits where its other keys do."""
    out = []
    if not lines:
        return out
    ind = indent(lines[0])
    for ln in lines:
        content = ln.strip()
        if indent(ln) == ind and (content == "-" or content.startswith("- ")):
            rest = content[1:].strip()
            out.append([" " * (ind + 2) + rest] if rest else [])
        elif indent(ln) > ind and out:
            out[-1].append(ln)
        else:
            raise Unreadable("a line that isn't an item of its list: %r" % content[:40])
    return out


def value(keys, name):
    return scalar(keys[name][0]) if name in keys else None


def bare(keys, name):
    """A key's value as written, without a trailing comment: a quoted scalar keeps its quotes."""
    return re.sub(r"\s+#.*$", "", keys[name][0].strip()) if name in keys else None


def fields(text):
    """A form's body fields, each as its keys."""
    top = mapping(lines_of(text))
    if "body" not in top or top["body"][0].strip():
        raise Unreadable("no body list")
    return [mapping(item) for item in items(top["body"][1])]


def forms():
    """Every issue form in the folder: each YAML file but config.yml."""
    found = sorted(TEMPLATES.glob("*.yml")) + sorted(TEMPLATES.glob("*.yaml"))
    return [p for p in found if p.name not in ("config.yml", "config.yaml")]


def upload_problems(name, text):
    """An upload field, or a field of a type the forms don't use."""
    problems = ["%s:%d: names the upload type" % (name, n) for n, line in enumerate(text.splitlines(), 1)
                if UPLOAD.match(line)]
    try:
        got = fields(text)
    except Unreadable as e:
        return problems + ["%s: %s" % (name, e)]
    if not got:
        problems.append("%s: no fields" % name)
    for keys in got:
        if value(keys, "type") not in FIELD_TYPES:
            problems.append("%s: a field of type %r" % (name, value(keys, "type")))
    return problems


def privacy_problems(name, text):
    """Anything but one privacy field, a checkboxes field whose every option has a label and is required by the bare
    boolean true (a quoted "true" is a string)."""
    try:
        got = [keys for keys in fields(text) if value(keys, "id") == "privacy"]
        if len(got) != 1:
            return ["%s: %d fields with the id privacy, want 1" % (name, len(got))]
        box = got[0]
        problems = []
        if value(box, "type") != "checkboxes":
            problems.append("%s: the privacy field is of type %r, not checkboxes" % (name, value(box, "type")))
        attributes = mapping(box["attributes"][1]) if "attributes" in box else {}
        options = [mapping(o) for o in items(attributes["options"][1])] if "options" in attributes else []
    except Unreadable as e:
        return ["%s: %s" % (name, e)]
    if not options:
        problems.append("%s: the privacy field has no option" % name)
    for n, option in enumerate(options, 1):
        if not value(option, "label"):
            problems.append("%s: the privacy field's option %d has no label" % (name, n))
        if bare(option, "required") != "true":
            problems.append("%s: the privacy field's option %d isn't required: true, the bare boolean" % (name, n))
    return problems


def add_problems(name, text):
    """Anything but one field with the id add: a dropdown labelled "Adding your result" whose options are
    ADD_ANSWERS in their order, required by the bare boolean true."""
    try:
        got = [keys for keys in fields(text) if value(keys, "id") == "add"]
        if len(got) != 1:
            return ["%s: %d fields with the id add, want 1" % (name, len(got))]
        field = got[0]
        attributes = mapping(field["attributes"][1]) if "attributes" in field else {}
        options = [scalar(o.strip()[1:]) for o in attributes["options"][1]] if "options" in attributes else []
        checks = mapping(field["validations"][1]) if "validations" in field else {}
    except Unreadable as e:
        return ["%s: %s" % (name, e)]
    problems = []
    if value(field, "type") != "dropdown":
        problems.append("%s: the add field is of type %r, not dropdown" % (name, value(field, "type")))
    if value(attributes, "label") != "Adding your result":
        problems.append("%s: the add field's label is %r" % (name, value(attributes, "label")))
    if tuple(options) != ADD_ANSWERS:
        problems.append("%s: the add field's options are %r" % (name, options))
    if bare(checks, "required") != "true":
        problems.append("%s: the add field isn't required: true, the bare boolean" % name)
    return problems


def benchmark_choice_problems(name, text):
    """The tried field's options without BENCHMARK_CHOICES, in their order and next to each other."""
    try:
        got = [keys for keys in fields(text) if value(keys, "id") == "tried"]
        if len(got) != 1:
            return ["%s: %d fields with the id tried, want 1" % (name, len(got))]
        attributes = mapping(got[0]["attributes"][1]) if "attributes" in got[0] else {}
        options = [scalar(o.strip()[1:]) for o in attributes["options"][1]] if "options" in attributes else []
    except Unreadable as e:
        return ["%s: %s" % (name, e)]
    first = options.index(BENCHMARK_CHOICES[0]) if BENCHMARK_CHOICES[0] in options else -1
    if first < 0 or tuple(options[first:first + len(BENCHMARK_CHOICES)]) != BENCHMARK_CHOICES:
        return ["%s: the tried field's options are %r" % (name, options)]
    return []


def linking_files():
    """The files that can link to a form: the documents, the forms, and the scripts and code that print a link."""
    out = list(ROOT.glob("*.md"))
    for folder, pattern in (("docs", "*.md"), ("claude-plugin", "*.md"), (".github", "*.md"), (".github", "*.yml"),
                            ("src", "*.py"), ("scripts", "*.py")):
        out += (ROOT / folder).rglob(pattern)
    return sorted(out)


def link_problems(where, text, names):
    """The links to a form that isn't one of `names` ({file name: the form's name}), and the links "[<name>
    report](...)" to a form of another name (a form's name can leave out "report"). A link's text may be split over two
    lines."""
    problems = ["%s: a link to %s, which is no form" % (where, got) for got in TEMPLATE.findall(text)
                if got not in names]
    for words, got in REPORT_LINK.findall(text):
        words = " ".join(words.split())
        if got in names and words.lower() != re.sub(r" report$", "", names[got]).lower():
            problems.append('%s: the link "%s report" leads to the form %r' % (where, words, names[got]))
    return problems


def guide_problems(text):
    """The places in SUPPORT.md that lead a benchmark's result elsewhere than to its own form: the table's row naming
    the benchmark, and the part of the paragraph on the five tests from its name up to the next benchmark's."""
    rows = [ln for ln in text.splitlines() if ln.startswith("| ")]
    five = "".join(ln for ln in text.splitlines() if ln.startswith("Five tests need no files of yours at all."))
    starts = sorted(five.find(words[1]) for words in GUIDE_WORDS.values())
    problems = []
    for form, (in_row, in_five) in sorted(GUIDE_WORDS.items()):
        at = five.find(in_five)
        part = five[at:min([s for s in starts if s > at] + [len(five)])] if at >= 0 else ""
        for where, got in (("the table", [TEMPLATE.findall(ln) for ln in rows if in_row in ln]),
                           ("the five tests", [TEMPLATE.findall(part)])):
            if got != [[form]]:
                problems.append("SUPPORT.md, %s: %s leads to %r" % (where, form, got))
    return problems


def form_problems(name, text):
    """A form with no name, description, title or labels, one with an id or a label two fields share, and one that names
    a script that isn't there."""
    problems = ["%s: names %s, which isn't there" % (name, s) for s in sorted(set(SCRIPT.findall(text)))
                if not (ROOT / s).is_file()]
    try:
        top = mapping(lines_of(text))
        got = fields(text)
        labels = [value(mapping(keys["attributes"][1]), "label") for keys in got if "attributes" in keys]
    except Unreadable as e:
        return problems + ["%s: %s" % (name, e)]
    problems += ["%s: no %s" % (name, key) for key in ("name", "description", "title", "labels")
                 if not (value(top, key) or "").strip("[]\"' ")]
    for what, given in (("id", [value(keys, "id") for keys in got]), ("label", labels)):
        problems += ["%s: the %s %r twice" % (name, what, v) for v in sorted({v for v in given if v})
                     if given.count(v) > 1]
    problems += ["%s: a field with no id" % name for keys in got
                 if value(keys, "type") != "markdown" and not value(keys, "id")]
    return problems


def file_asked_problems(name, text):
    """Anything but one field with the id benchmark whose description, whole, asks for no file: none to drag, drop,
    attach or upload."""
    try:
        got = [keys for keys in fields(text) if value(keys, "id") == "benchmark"]
        if len(got) != 1:
            return ["%s: %d fields with the id benchmark, want 1" % (name, len(got))]
        inline, under = mapping(got[0]["attributes"][1]).get("description", ("", []))
        description = "\n".join([inline] + under)
    except Unreadable as e:
        return ["%s: %s" % (name, e)]
    return ["%s: the benchmark field asks for a file" % name] if FILE_ASKED.search(description) else []


def config_problems(text):
    """Blank issues not enabled by the bare boolean true (a quoted "true" is a string), or no contact link to the
    private security advisory form."""
    try:
        top = mapping(lines_of(text))
        links = [mapping(i) for i in items(top["contact_links"][1])] if "contact_links" in top else []
    except Unreadable as e:
        return ["config.yml: %s" % e]
    problems = []
    if bare(top, "blank_issues_enabled") != "true":
        problems.append("config.yml: blank issues aren't enabled by the bare boolean true")
    if not any((value(link, "url") or "").endswith(ADVISORY) for link in links):
        problems.append("config.yml: no contact link to the private security advisory form")
    return problems


class TestTheForms(unittest.TestCase):
    def read(self, path):
        self.assertTrue(path.is_file(), "%s is missing" % path.relative_to(ROOT))
        return path.read_text(encoding="utf-8")

    def changed(self, text, old, new):
        self.assertEqual(text.count(old), 1, "the change's text isn't in the form once: %r" % old)
        return text.replace(old, new)

    def test_the_three_forms_are_there(self):
        self.assertEqual([n for n in FORMS if not (TEMPLATES / n).is_file()], [])
        self.assertTrue(set(FORMS) <= {p.name for p in forms()})

    def test_every_form_has_one_required_privacy_box(self):
        for path in forms():
            with self.subTest(form=path.name):
                self.assertEqual(privacy_problems(path.name, self.read(path)), [])

    def test_no_form_has_an_upload_field(self):
        for path in forms():
            with self.subTest(form=path.name):
                self.assertEqual(upload_problems(path.name, self.read(path)), [])

    def test_the_privacy_rule_catches_what_it_is_for(self):
        text = self.read(TEMPLATES / FORMS[0])
        box = "  - type: checkboxes\n    id: privacy\n"
        tick = "\n          required: true\n"
        another = "\n          required: true\n        - label: Also\n"     # a second option, not required
        for bad in (self.changed(text, tick, "\n          required: false\n"),
                    self.changed(text, tick, "\n"),
                    self.changed(text, tick, '\n          required: "true"\n'),     # a string, not the boolean
                    self.changed(text, tick, "\n          required: 'true'\n"),
                    self.changed(text, "    id: privacy\n", "    id: read\n"),
                    self.changed(text, box, "  - type: dropdown\n    id: privacy\n"),
                    text + text[text.index(box):],
                    self.changed(text, tick, another)):
            self.assertNotEqual(privacy_problems("form", bad), [])

    def test_every_form_that_takes_a_result_asks_adding_your_result(self):
        for name in RESULT_FORMS:
            with self.subTest(form=name):
                self.assertEqual(add_problems(name, self.read(TEMPLATES / name)), [])

    def test_the_adding_rule_catches_what_it_is_for(self):
        text = self.read(TEMPLATES / RESULT_FORMS[0])
        field = text[text.index("  - type: dropdown\n    id: add\n"):]
        field = field[:field.index("\n  - type:", 1) + 1] if "\n  - type:" in field[1:] else field
        for bad in (self.changed(text, "        - Don't add it\n", ""),
                    self.changed(text, "        - Add it, without my username\n        - Don't add it\n",
                                 "        - Don't add it\n        - Add it, without my username\n"),
                    self.changed(text, "      label: Adding your result\n", "      label: Adding it\n"),
                    self.changed(text, "    id: add\n", "    id: consent\n"),
                    self.changed(text, "  - type: dropdown\n    id: add\n", "  - type: checkboxes\n    id: add\n"),
                    text + field):
            self.assertNotEqual(add_problems("form", bad), [])
        required = field[field.index("    validations:\n"):]
        for flag in ("\n", '"true"\n', "false\n"):
            again = self.changed(text, field, field.replace(required, "    validations:\n      required: " + flag))
            self.assertNotEqual(add_problems("form", again), [])

    def test_the_test_report_offers_every_benchmark(self):
        self.assertEqual(benchmark_choice_problems("3-test-report.yml", self.read(TEMPLATES / "3-test-report.yml")),
                         [])

    def test_the_benchmark_choices_rule_catches_what_it_is_for(self):
        text = self.read(TEMPLATES / "3-test-report.yml")
        both = "        - the SciFact benchmark\n        - the Belebele benchmark\n"
        for bad in (self.changed(text, "        - the Belebele benchmark\n", ""),
                    self.changed(text, both, "        - the Belebele benchmark\n        - the SciFact benchmark\n"),
                    self.changed(text, both, "        - the SciFact benchmark\n        - uninstalling\n"
                                             "        - the Belebele benchmark\n"),
                    self.changed(text, "    id: tried\n", "    id: tested\n")):
            self.assertNotEqual(benchmark_choice_problems("form", bad), [])

    def names(self):
        return {p.name: value(mapping(lines_of(self.read(p))), "name") for p in forms()}

    def test_every_link_to_a_form_names_the_right_one(self):
        names = self.names()
        for path in linking_files():
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertEqual(link_problems(path.name, text, names), [])

    def test_the_guide_and_the_benchmarks_own_pages_link_to_every_result_form(self):
        pages = "\n".join(self.read(p) for p in sorted((ROOT / "docs").glob("*.md")))
        self.assertEqual(sorted(set(RESULT_FORMS) - set(TEMPLATE.findall(pages))), [])
        self.assertEqual(sorted(GUIDE_WORDS), sorted(RESULT_FORMS))
        self.assertEqual(guide_problems(self.read(SUPPORT)), [])

    def test_the_guide_rule_catches_one_place_put_back(self):
        text = self.read(SUPPORT)
        for form in RESULT_FORMS:
            link = r"\[[^\[\]]* report\]\([^()]*template=%s\)" % re.escape(form)
            places = [m.span() for m in re.finditer(link, text)]
            self.assertEqual(len(places), 2, form)
            for start, end in places:
                with self.subTest(form=form, at=start):
                    old = "[test report](https://github.com/RazorII/hayfind/issues/new?template=3-test-report.yml)"
                    self.assertEqual(len(guide_problems(text[:start] + old + text[end:])), 1)
                    self.assertEqual(len(guide_problems(text[:start] + "report" + text[end:])), 1)

    def test_every_form_has_its_heads_its_own_ids_and_scripts_that_are_there(self):
        for path in forms():
            with self.subTest(form=path.name):
                self.assertEqual(form_problems(path.name, self.read(path)), [])
        names = list(self.names().values())
        self.assertEqual(len(names), len(set(names)))

    def test_the_form_rule_catches_what_it_is_for(self):
        text = self.read(TEMPLATES / "7-files-and-pdfs.yml")
        title, labels = 'title: "Files and PDFs: "\n', 'labels: ["test report"]\n'
        for bad in (self.changed(text, "    id: notes\n", "    id: table\n"),
                    self.changed(text, "    id: notes\n", ""),
                    self.changed(text, "      label: Notes\n", "      label: The table\n"),
                    self.changed(text, "scripts/bench_files.py", "scripts/bench_file.py"),
                    self.changed(text, "scripts/bench_files.py", "scripts/bench_files"),
                    self.changed(text, title, ""), self.changed(text, title, 'title: ""\n'),
                    self.changed(text, labels, ""), self.changed(text, labels, "labels: []\n"),
                    self.changed(text, "name: Files and PDFs report\n", "")):
            self.assertEqual(len(form_problems("form", bad)), 1)

    def test_the_link_rule_catches_what_it_is_for(self):
        names = self.names()
        link = "a [%s](https://github.com/RazorII/hayfind/issues/new?template=%s)"
        self.assertEqual(link_problems("doc", link % ("Files and\nPDFs report", "7-files-and-pdfs.yml"), names), [])
        self.assertEqual(link_problems("doc", link % ("report form", "4-runner-speed.yml"), names), [])
        for words, form in (("Files and PDFs report", "7-files-pdfs.yml"), ("report form", "7-files-and-pdfs.yaml"),
                            ("Files and PDFs report", "3-test-report.yml"), ("test report", "7-files-and-pdfs.yml")):
            self.assertEqual(len(link_problems("doc", link % (words, form), names)), 1, (words, form))

    def test_the_test_report_takes_no_benchmark_file(self):
        text = self.read(TEMPLATES / "3-test-report.yml")
        self.assertEqual(file_asked_problems("3-test-report.yml", text), [])
        for ask in ("Or drag it here.", "Or drop it here.", "Or attach it here.", "Attaching it works too.",
                    "Or upload it here."):
            self.assertEqual(len(file_asked_problems("form", self.changed(text, "Link that issue here.", ask))), 1, ask)
        line = "      description: A benchmark's file goes"
        for bad in (self.changed(text, line, "      description: |\n        Attach it here. A benchmark's file goes"),
                    self.changed(text, "    id: benchmark\n", "    id: result-file\n")):
            self.assertNotEqual(file_asked_problems("form", bad), [])

    def test_the_upload_rule_catches_what_it_is_for(self):
        text = self.read(TEMPLATES / FORMS[0])
        field = "  - type: %s\n    id: files\n    attributes:\n      label: Files\n"
        for kind in ("upload", '"upload"', "file"):
            self.assertNotEqual(upload_problems("form", text + field % kind), [])
        self.assertNotEqual(upload_problems("form", text + "  type: upload\n"), [])
        self.assertNotEqual(upload_problems("form", self.changed(text, "body:\n", "body: []\n")), [])


class TestTheChooser(unittest.TestCase):
    def read(self):
        self.assertTrue(CONFIG.is_file(), "%s is missing" % CONFIG.relative_to(ROOT))
        return CONFIG.read_text(encoding="utf-8")

    def changed(self, text, old, new):
        self.assertEqual(text.count(old), 1, "the change's text isn't in config.yml once: %r" % old)
        return text.replace(old, new)

    def test_blank_issues_stay_enabled_and_the_security_route_is_private(self):
        self.assertEqual(config_problems(self.read()), [])

    def test_the_chooser_rules_catch_what_they_are_for(self):
        text = self.read()
        for bad in (self.changed(text, "blank_issues_enabled: true\n", "blank_issues_enabled: false\n"),
                    self.changed(text, "blank_issues_enabled: true\n", ""),
                    self.changed(text, "blank_issues_enabled: true\n", 'blank_issues_enabled: "true"\n'),  # a string
                    self.changed(text, "blank_issues_enabled: true\n", "blank_issues_enabled: 'true'\n"),
                    self.changed(text, ADVISORY + "\n", "/issues/new\n")):
            self.assertNotEqual(config_problems(bad), [])

    def test_the_guide_the_forms_link_to_is_there(self):
        self.assertTrue(SUPPORT.is_file(), "SUPPORT.md is missing")


if __name__ == "__main__":
    unittest.main()
