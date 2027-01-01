"""test_s_build_pins.py: the build backend is pinned exactly on every Python the package supports.

    scripts/run-tests.sh test_s_build_pins

pyproject.toml's [build-system] pins the backend and every package it pulls in, so a wheel or a tag archive is
built with what it was tested with. hatchling 1.28 and later need Python 3.10 and requires-python starts at 3.9,
so Python 3.9 takes an older hatchling behind a python_version marker: with one pin for every Python, a source
build on 3.9 (an sdist, a git URL on the system Python) can't install its backend at all.

The checks read pyproject.toml as text and evaluate each requirement's marker on every minor version requires-python
admits. Every requirement is an exact pin, with at most one python_version comparison as its marker. On each minor,
the pins that apply hold one version of each name; they are exactly the dependency closure there of the backend and of
the metadata hooks pyproject.toml sets up (no package missing, none extra), each admits that Python and meets every
lower bound the others set; and a minor takes the newest pinned version of a package unless that version can't run
there, so an older backend goes only where it must. PINNED records each pinned version's Requires-Python and
Requires-Dist (its extras left out) as its wheel's METADATA gives them: a pin with no row fails, so a new version's
metadata is read before it is pinned, and a row nothing pins any more fails too.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import re
import unittest

from _harness import ROOT  # noqa: E402  (refuses a real HOME; puts the package on sys.path)

PYPROJECT = ROOT / "pyproject.toml"

# (name, version): (Requires-Python, Requires-Dist without extras), from each wheel's METADATA.
PINNED = {
    ("hatchling", "1.33.0"): (">=3.10", ("packaging>=24.2", "pathspec>=0.10.1", "pluggy>=1.0.0",
                                         "tomli>=1.2.2; python_version < '3.11'", "tomlkit>=0.11.1",
                                         "trove-classifiers")),
    ("hatchling", "1.27.0"): (">=3.8", ("packaging>=24.2", "pathspec>=0.10.1", "pluggy>=1.0.0",
                                        "tomli>=1.2.2; python_version < '3.11'", "trove-classifiers")),
    ("hatch-fancy-pypi-readme", "25.1.0"): (">=3.8", ("hatchling", "tomli; python_version < '3.11'")),
    ("packaging", "26.3"): (">=3.9", ()),
    ("pathspec", "1.1.1"): (">=3.9", ()),
    ("pluggy", "1.7.0"): (">=3.10", ()),
    ("pluggy", "1.6.0"): (">=3.9", ()),
    ("tomli", "2.5.0"): (">=3.8", ()),
    ("tomlkit", "0.15.2"): (">=3.9", ()),
    ("trove-classifiers", "2026.9.21.13"): ("", ()),
}

EXACT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([0-9][0-9.]*)(?:; python_version (<|>=) '(\d+)\.(\d+)')?$")
REQ = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:(>=|<=|==|!=|<|>)\s*([0-9][0-9.]*))?\s*(?:;\s*(.*))?$")
MARKER = re.compile(r"^python_version\s*(>=|<=|==|!=|<|>)\s*'(\d+)\.(\d+)'$")
OPS = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b, "==": lambda a, b: a == b,
       "!=": lambda a, b: a != b, "<": lambda a, b: a < b, ">": lambda a, b: a > b}


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def vtuple(v):
    t = tuple(int(x) for x in v.split("."))
    return t + (0,) * (4 - len(t))


def holds(marker, minor):
    """Whether a marker (one python_version comparison, or none) holds on (3, minor)."""
    if not marker:
        return True
    m = MARKER.match(marker.strip())
    if not m:
        raise ValueError("a marker that isn't one python_version comparison: %s" % marker)
    return OPS[m.group(1)]((3, minor), (int(m.group(2)), int(m.group(3))))


def admits(requires_python, minor):
    """Whether a Requires-Python of >= clauses (or none) admits (3, minor)."""
    for low in re.findall(r">=\s*(\d+\.\d+)", requires_python):
        if (3, minor) < tuple(int(x) for x in low.split(".")):
            return False
    return True


def build_system(text):
    """(requires, build-backend) of a pyproject.toml's [build-system], read as text (no tomllib on 3.9)."""
    section = re.search(r"^\[build-system\][ \t]*\n(.*?)(?=^\[|\Z)", text, re.M | re.S)
    if not section:
        raise ValueError("no [build-system] table")
    body = section.group(1)
    arr = re.search(r"^requires = \[\n(.*?)^\]", body, re.M | re.S)
    backend = re.search(r'^build-backend = "([^"]+)"[ \t]*$', body, re.M)
    if not arr or not backend:
        raise ValueError("no requires array, one item a line, or no build-backend")
    items = []
    for line in arr.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r'^"([^"]*)",$', line)
        if not m:
            raise ValueError("a requires line that isn't one quoted item and a comma: %s" % line)
        items.append(m.group(1))
    return items, backend.group(1)


def supported_minors(text):
    """The 3.x minors requires-python admits: from its >= bound up to, not including, its < bound."""
    m = re.search(r'^requires-python = ">=3\.(\d+),<3\.(\d+)"$', text, re.M)
    if not m:
        raise ValueError("requires-python isn't >=3.X,<3.Y")
    return list(range(int(m.group(1)), int(m.group(2))))


def problems(text, pinned=PINNED):
    """What is wrong with a pyproject.toml's build pins, as sentences; [] when nothing is."""
    out = []
    items, backend = build_system(text)
    minors = supported_minors(text)
    pins = []
    for item in items:
        m = EXACT.match(item)
        if not m:
            out.append("%s: not an exact pin with at most one python_version < or >= marker" % item)
            continue
        marker = "python_version %s '%s.%s'" % m.group(3, 4, 5) if m.group(3) else ""
        pins.append((norm(m.group(1)), m.group(2), marker))
    keys = {(n, v) for n, v, _ in pins}
    out.extend("%s==%s: no row in PINNED (read its METADATA first)" % k for k in sorted(keys - set(pinned)))
    if out:
        return out                      # the checks below need every pin's row
    out.extend("PINNED row %s==%s: nothing pins it" % k for k in sorted(set(pinned) - keys))
    if len(keys) != len(pins):
        out.append("a name and version pinned twice")
    root = norm(backend.split(".")[0])
    # a hook's table is named after its package: hatch-fancy-pypi-readme registers "fancy-pypi-readme"
    hooks = sorted({"hatch-" + h for h in re.findall(r"^\[+tool\.hatch\.metadata\.hooks\.([a-z0-9-]+)", text, re.M)})
    for minor in minors:
        here = [(n, v) for n, v, mk in pins if holds(mk, minor)]
        names = [n for n, _ in here]
        for n in sorted(set(names)):
            if names.count(n) > 1:
                out.append("3.%d takes %s twice" % (minor, n))
        take = dict(here)
        for n, v in here:
            if not admits(pinned[(n, v)][0], minor):
                out.append("3.%d takes %s==%s, which needs Python %s" % (minor, n, v, pinned[(n, v)][0]))
        for n in sorted({k[0] for k in keys}):
            versions = sorted((v for k, v in keys if k == n), key=vtuple)
            runs = [v for v in versions if admits(pinned[(n, v)][0], minor)]
            if n in take and runs and take[n] != runs[-1]:
                out.append("3.%d takes %s==%s, though %s==%s runs there" % (minor, n, take[n], n, runs[-1]))
        if root not in take:
            out.append("3.%d takes no %s, the build backend" % (minor, root))
            continue
        out.extend("3.%d takes no %s, whose metadata hook is set up" % (minor, h) for h in hooks if h not in take)
        roots = [root] + [h for h in hooks if h in take]
        need, todo = set(roots), list(roots)
        while todo:
            n = todo.pop()
            for req in pinned[(n, take[n])][1]:
                r = REQ.match(req)
                dep, op, ver, mk = norm(r.group(1)), r.group(2), r.group(3), r.group(4)
                if not holds(mk, minor):
                    continue
                if dep not in take:
                    out.append("3.%d: %s==%s needs %s, which no pin gives there" % (minor, n, take[n], dep))
                    continue
                if op and not OPS[op](vtuple(take[dep]), vtuple(ver)):
                    out.append("3.%d: %s==%s needs %s%s%s, not %s" % (minor, n, take[n], dep, op, ver, take[dep]))
                if dep not in need:
                    need.add(dep)
                    todo.append(dep)
        out.extend("3.%d takes %s==%s, which nothing there needs" % (minor, n, take[n])
                   for n in sorted(set(take) - need))
    return out


def text_with_requires(lines):
    """The real pyproject.toml with its requires array replaced by these items."""
    text = PYPROJECT.read_text(encoding="utf-8")
    body = "".join('  "%s",\n' % line for line in lines)
    return re.sub(r"^requires = \[\n.*?^\]", lambda m: "requires = [\n%s]" % body, text, count=1, flags=re.M | re.S)


class TestTheBuildPins(unittest.TestCase):
    def setUp(self):
        if not PYPROJECT.exists():
            self.skipTest("no pyproject.toml beside the tests")
        self.text = PYPROJECT.read_text(encoding="utf-8")
        self.items, self.backend = build_system(self.text)

    def test_the_pins_hold_on_every_supported_python(self):
        self.assertEqual(problems(self.text), [])

    def test_every_requirement_is_an_exact_pin(self):
        for item in self.items:
            self.assertRegex(item, EXACT, item)

    def test_the_backend_is_hatchling(self):
        self.assertEqual(self.backend, "hatchling.build")

    def test_the_supported_pythons_run_from_the_oldest_to_the_newest_listed(self):
        minors = supported_minors(self.text)
        listed = [int(v) for v in re.findall(r'"Programming Language :: Python :: 3\.(\d+)"', self.text)]
        self.assertEqual((minors[0], minors[-1]), (min(listed), max(listed)))

    def taken(self, name, minor):
        """The versions of name the requires array gives (3, minor)."""
        out = []
        for item in self.items:
            m = EXACT.match(item)
            marker = "python_version %s '%s.%s'" % m.group(3, 4, 5) if m.group(3) else ""
            if norm(m.group(1)) == name and holds(marker, minor):
                out.append(m.group(2))
        return out

    def test_the_oldest_python_takes_a_backend_that_runs_there(self):
        oldest = supported_minors(self.text)[0]
        backend = self.taken("hatchling", oldest)
        self.assertEqual(len(backend), 1, backend)
        self.assertTrue(admits(PINNED[("hatchling", backend[0])][0], oldest), backend)

    def test_every_python_the_newest_backend_runs_on_takes_it(self):
        newest = max((v for n, v in PINNED if n == "hatchling"), key=vtuple)
        for minor in supported_minors(self.text):
            if admits(PINNED[("hatchling", newest)][0], minor):
                self.assertEqual(self.taken("hatchling", minor), [newest], "3.%d" % minor)


class TestTheChecksCatchWhatTheyAreFor(unittest.TestCase):
    def setUp(self):
        if not PYPROJECT.exists():
            self.skipTest("no pyproject.toml beside the tests")
        self.items, _ = build_system(PYPROJECT.read_text(encoding="utf-8"))

    def changed(self, old, new):
        self.assertIn(old, self.items)
        return [new if i == old else i for i in self.items if new is not None or i != old]

    def assertProblem(self, lines, want, pinned=PINNED):
        got = problems(text_with_requires(lines), pinned)
        self.assertTrue(any(want in p for p in got), (want, got))

    def test_one_backend_for_every_python_leaves_the_oldest_without_one(self):
        # the shape before: one hatchling and one pluggy for every Python
        lines = [i for i in self.items if "< '3.10'" not in i]
        lines = [i.split(";")[0] if i.split("==")[0] in ("hatchling", "pluggy", "tomlkit") else i for i in lines]
        lines = [i for i in lines if not i.startswith("tomli==")]
        self.assertProblem(lines, "3.9 takes hatchling==1.33.0, which needs Python >=3.10")
        self.assertProblem(lines, "3.9 takes pluggy==1.7.0, which needs Python >=3.10")
        self.assertProblem(lines, "3.9: hatchling==1.33.0 needs tomli, which no pin gives there")

    def test_a_package_the_backend_needs_left_unpinned_is_caught(self):
        self.assertProblem(self.changed("tomli==2.5.0; python_version < '3.11'", None),
                           "3.10: hatchling==1.33.0 needs tomli, which no pin gives there")

    def test_a_pin_nothing_needs_is_caught(self):
        self.assertProblem(self.changed("tomlkit==0.15.2; python_version >= '3.10'", "tomlkit==0.15.2"),
                           "3.9 takes tomlkit==0.15.2, which nothing there needs")
        self.assertProblem(self.changed("tomli==2.5.0; python_version < '3.11'", "tomli==2.5.0"),
                           "3.11 takes tomli==2.5.0, which nothing there needs")

    def test_a_hook_without_its_pin_and_a_pin_without_its_hook_are_caught(self):
        self.assertProblem(self.changed("hatch-fancy-pypi-readme==25.1.0", None),
                           "3.9 takes no hatch-fancy-pypi-readme, whose metadata hook is set up",
                           {k: v for k, v in PINNED.items() if k[0] != "hatch-fancy-pypi-readme"})
        bare = PYPROJECT.read_text(encoding="utf-8").replace("metadata.hooks.fancy-pypi-readme", "unused")
        self.assertIn("3.9 takes hatch-fancy-pypi-readme==25.1.0, which nothing there needs", problems(bare))

    def test_two_pins_of_one_name_on_one_python_are_caught(self):
        self.assertProblem(self.changed("hatchling==1.27.0; python_version < '3.10'", "hatchling==1.27.0"),
                           "3.10 takes hatchling twice")

    def test_an_older_backend_where_the_newest_runs_is_caught(self):
        moved = {"hatchling==1.33.0; python_version >= '3.10'": "hatchling==1.33.0; python_version >= '3.11'",
                 "hatchling==1.27.0; python_version < '3.10'": "hatchling==1.27.0; python_version < '3.11'"}
        self.assertTrue(set(moved) <= set(self.items))
        self.assertProblem([moved.get(i, i) for i in self.items],
                           "3.10 takes hatchling==1.27.0, though hatchling==1.33.0 runs there")

    def test_a_loose_pin_or_another_marker_is_caught(self):
        self.assertProblem(self.changed("packaging==26.3", "packaging>=26.3"), "packaging>=26.3: not an exact pin")
        self.assertProblem(self.changed("packaging==26.3", "packaging==26.3; sys_platform == 'darwin'"),
                           "not an exact pin with at most one python_version")

    def test_a_pin_with_no_metadata_row_and_a_stale_row_are_caught(self):
        self.assertProblem(self.changed("packaging==26.3", "packaging==26.4"), "packaging==26.4: no row in PINNED")
        pinned = dict(PINNED)
        pinned[("packaging", "26.2")] = (">=3.9", ())
        self.assertProblem(self.items, "PINNED row packaging==26.2: nothing pins it", pinned)

    def test_a_bound_a_pin_misses_is_caught(self):
        pinned = dict(PINNED)
        pinned[("hatchling", "1.27.0")] = (">=3.8", ("packaging>=99", "pathspec>=0.10.1", "pluggy>=1.0.0",
                                                     "tomli>=1.2.2; python_version < '3.11'", "trove-classifiers"))
        self.assertProblem(self.items, "3.9: hatchling==1.27.0 needs packaging>=99, not 26.3", pinned)


if __name__ == "__main__":
    unittest.main()
