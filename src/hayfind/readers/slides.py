"""slides.py: reads presentations: .pptx, .pptm, .ppsx and .odp. What is inside a file says which it is, not its name.

  read(path)   a child.Record, one Part of the kind "slide" for each slide that holds something

A slide's Part has its number in the presentation's order, from 1, hidden slides and empty ones counted, its title as
the label, `hidden`, and as `lines` its paragraphs and tables in the order the file has them, then its notes, "Notes: "
in front of the first. The title is among the lines too. A table is a child.Table with the title as its label and one
row for each of its rows, so child.write has it checked for passwords; a cell keeps its line breaks for that check. A
paragraph is one line, with every run of white space as one space.

Left out: slide number, date, header and footer, on the slide and on its notes page; pictures and what is said about
them, charts, SmartArt and other things put in, comments, and what a master or layout shows. Macros are never opened. An
empty slide has no Part.

The slides and their order come from the list in the presentation, never from the parts' names, and a slide's notes from
its own relations. A slide or a notes page is read once, where it is named first: an entry that names it again, or names
nothing in the file, keeps its number and gives nothing. After MAX_LISTED entries the list is cut. An .odp has its
slides one after the other in content.xml, each with its notes inside, and a slide is hidden there by its style.

A file that is damaged, hostile or something else gives a Record with the flag "unreadable" and no text at all, also
when only one slide is the reason; one that wants a password has the flag "locked". An OSError from the disk is raised.

A table inside a table, or a row or cell where none belongs, is refused: its text couldn't be checked as a table.

Text is counted in a child.Budget while it is read, and the reading ends when the Budget is spent. RULES goes up with
any change to the text this module gives.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

from hayfind import cuts
from hayfind.readers.child import MAX_CELLS, MAX_LABEL, MAX_PARTS, MAX_TEXT, Budget, Part, Record, Table
from hayfind.readers.unpack import Package, Refused
from hayfind.readers.xml_parts import END, MAX_NAME, START, TEXT, events, relations

RULES = "1"
MAX_LISTED = 20_000                 # entries of the list of slides that are looked at

_NOTES = "Notes: "
_BOXES_LEFT_OUT = frozenset(("sldNum", "dt", "hdr", "ftr", "sldImg"))
_TITLES = frozenset(("title", "ctrTitle"))

MAX_HIDING = 10_000                 # styles of an .odp that hide a slide: their names are kept, up to MAX_NAME each
_FRAMES_LEFT_OUT = frozenset(("header", "footer", "date-time", "page-number", "page"))
_ODP_LEFT_OUT = frozenset((         # with everything inside: comments, fields, things put in, what is said about them
    "office:annotation", "office:binary-data", "office:forms", "draw:object", "text:page-number", "text:date",
    "text:time", "presentation:date-time", "presentation:footer", "presentation:header", "?:title", "?:desc"))


class _Slide(object):
    """One slide's text while it is read. `out` is where it goes: `lines` or `notes`. `titled` is true inside a title's
    box. `full` is true once something was left out and nothing more can be kept."""

    def __init__(self, budget):
        self.budget = budget
        self.lines, self.notes, self.title = [], [], []
        self.out, self.titled, self.cut, self.full = self.lines, False, False, False
        self._open = 0                                   # paragraphs that aren't at their end
        self._said, self._held = [], 0                   # the paragraph's text; characters not in the budget yet
        self._table = self._row = self._cell = None      # the rows, a row's cells, a cell's paragraphs
        self._empty = 0                                  # empty cells since the row's last one with text

    def text(self, s, whole=True):
        if not self._open:
            return
        room = MAX_TEXT - self._held
        if len(s) > room or not whole:
            self.cut = True
            if room >= 0:                                # a word can stand in several pieces: the paragraph's end is cut
                self._said, self._held = [cuts.ended("".join(self._said) + s[:room])], MAX_TEXT + 1
        elif s:
            self._said.append(s)
            self._held += len(s)

    def _counted(self, got):
        kept, whole = got
        if not whole:
            self.cut = True
            self.full = self.full or self.budget.spent
        return kept

    def _paragraph(self):
        """Puts away what the paragraph has so far."""
        said, self._said = "".join(self._said), []
        said = "\n".join(x for x in (" ".join(y.split()) for y in said.split("\n")) if x)
        if self._cell is not None:
            if said:
                self._cell.append(said)
            return
        self._held = 0
        said = self._counted(self.budget.line(said.replace("\n", " ")))
        if said:
            self.out.append(said)
            if self.titled and self.out is self.lines:
                self.title.append(said)

    def start_paragraph(self):
        if self._open:                                   # one inside another: what came before it is one of its own
            self._paragraph()
        elif self._table is not None and self._cell is None:
            raise Refused("nested")
        self._open += 1

    def end_paragraph(self):
        self._paragraph()
        self._open -= 1

    def start_table(self):
        if self._table is not None:
            raise Refused("nested")
        if self._open:
            self._paragraph()
        self._table, self._no = [], 0
        self.out.append(Table("", self._table))

    def end_table(self):
        if not self._table:                              # it is still the last thing in `out`
            self.out.pop()
        self._table = None

    def start_row(self):
        if self._table is None or self._row is not None:
            raise Refused("nested")
        self._row, self._empty = [], 0

    def end_row(self, times=1):
        cells, self._row, self._held = self._row, None, 0
        if not cells:
            self._no += times
        for _ in range(times if cells else 0):
            self._no += 1
            kept, whole = self.budget.row(cells)
            self._counted((kept, whole))
            if kept:
                self._table.append((self._no, kept))
            if not whole:
                break

    def start_cell(self):
        if self._row is None or self._cell is not None:
            raise Refused("nested")
        self._cell = []

    def end_cell(self, times=1):
        said, self._cell = "\n".join(self._cell), None
        if not said:
            self._empty += times
            return
        room = MAX_CELLS - len(self._row) - self._empty
        if times > room:
            self.cut = True
        if room > 0:
            self._row += [""] * self._empty + [said] * min(times, room)
            self._empty = 0

    def part(self, no, hidden):
        """The slide's Part, None when it holds nothing."""
        title = " ".join(self.title)
        lines, notes = ([Table(title, x.rows) if isinstance(x, Table) else x for x in held
                         if not isinstance(x, Table) or x.rows] for held in (self.lines, self.notes))
        if notes:
            if isinstance(notes[0], Table):
                notes.insert(0, _NOTES)
            else:
                notes[0] = _NOTES + notes[0]
        if not (lines or notes or self.cut):
            return None
        self.budget.text -= min(len(title), MAX_LABEL)
        return Part("slide", no, title, hidden, None, lines + notes, self.cut)


def _add(parts, part):
    """Adds a slide's Part, if there is one, and says whether there is room for more. The one Part too many shows
    child.write that the file is cut."""
    if part is not None:
        parts.append(part)
    return len(parts) <= MAX_PARTS

# ------------------------------------------------------------------ .pptx, .pptm, .ppsx


def _started(stream, root):
    """The part's events behind its first tag, and that tag's attributes; the tag has to be `root`."""
    found = events(stream)
    for what, name, value in found:
        if what == START:
            if name != root:
                raise Refused("another_kind")
            return found, value
    raise Refused("xml")


def _page(package, part, root, slide):
    """Reads a slide or a notes page into `slide`, and gives its first tag's attributes."""
    with package.open(part) as stream:
        found, about = _started(stream, root)
        box, left_out, field, text = False, False, False, False
        for what, name, value in found:
            if what == TEXT:
                if text:
                    slide.text(name, value)
                continue
            if name == "p:sp":
                if box and what == START:
                    raise Refused("nested")
                box, left_out, slide.titled = what == START, False, False
            elif name == "p:ph" and what == START and box:
                kind = value.get("type", "")
                left_out, slide.titled = kind in _BOXES_LEFT_OUT, kind in _TITLES
            elif left_out:
                continue
            elif name == "a:t":
                text = what == START and not field
            elif name == "a:fld":
                kind = value.get("type", "") if what == START else ""
                field = kind == "slidenum" or kind.startswith("datetime")
            elif name == "a:br":
                if what == START:
                    slide.text("\n")
            elif name == "a:p":
                slide.start_paragraph() if what == START else slide.end_paragraph()
            elif name == "a:tc":
                slide.start_cell() if what == START else slide.end_cell()
            elif name == "a:tr":
                slide.start_row() if what == START else slide.end_row()
            elif name == "a:tbl":
                slide.start_table() if what == START else slide.end_table()
            if slide.full:
                break
    return about


def _listed(package, main):
    """The slides in the presentation's order, [(number, part)], each once, and whether the list was cut."""
    known, out, seen, no = relations(package, main), [], set(), 0
    with package.open(main) as stream:
        for what, name, value in _started(stream, "p:presentation")[0]:
            if what != START or name != "p:sldId":
                continue
            if no == MAX_LISTED:
                return out, True
            no += 1
            to = known.get(value.get("r:id"))
            if to is not None and to.kind == "slide" and to.part not in seen:
                seen.add(to.part)
                out.append((no, to.part))
    return out, False


def _first(package, part, kind):
    return next((r.part for r in relations(package, part).values() if r.kind == kind), None)


def _ooxml(package, main):
    listed, cut = _listed(package, main)
    budget, parts, seen = Budget(), [], set()
    for no, name in listed:
        slide = _Slide(budget)
        about = _page(package, name, "p:sld", slide)
        notes = _first(package, name, "notesSlide") if not slide.full else None
        if notes is not None and notes not in seen:
            seen.add(notes)
            slide.out = slide.notes
            _page(package, notes, "p:notes", slide)
        if not _add(parts, slide.part(no, about.get("show") in ("0", "false"))) or slide.full:
            break
    return Record("", parts, ("cut",) if cut else ())

# ------------------------------------------------------------------ .odp


def _times(value):
    """How often a cell or row stands there: 1 where that isn't said, a billion for any larger number."""
    if not value.isdigit() or not value.isascii():
        return 1
    return min(int(value[:20]), 10 ** 9) or 1


def _locked(package):
    if "META-INF/manifest.xml" not in package:
        return False
    with package.open("META-INF/manifest.xml") as stream:
        return any(what == START and name == "manifest:encryption-data" for what, name, _value in events(stream))


class _Odp(object):
    """content.xml while it is read: tag() gets every tag that isn't inside something left out."""

    def __init__(self):
        self.budget, self.parts = Budget(), []
        self.talk, self.slide, self.no, self.hidden = False, None, 0, False
        self._style, self._hiding = "", set()
        self._title = 0                                  # tags open since the title's box began, with it
        self._repeats = []                               # how often the open row and the open cell stand there

    def style(self, name, value):
        if name == "style:style":
            self._style = value.get("style:name", "")
        elif value.get("presentation:visibility") == "hidden":
            if len(self._hiding) == MAX_HIDING or len(self._style) > MAX_NAME:
                raise Refused("too_many")
            self._hiding.add(self._style)

    def end_slide(self):
        """Puts the slide away, and says whether there is room for more."""
        slide, self.slide = self.slide, None
        return _add(self.parts, slide.part(self.no, self.hidden)) and not slide.full

    def start(self, name, value):
        slide = self.slide
        if self._title:
            self._title += 1
        if name == "office:presentation":
            self.talk = True
        elif name in ("style:style", "style:drawing-page-properties"):
            self.style(name, value)
        elif name == "draw:page":
            if slide is not None:
                raise Refused("nested")
            self.slide, self.no = _Slide(self.budget), self.no + 1
            self.hidden = value.get("draw:style-name") in self._hiding
        elif slide is None:
            return
        elif name in ("text:p", "text:h"):
            slide.start_paragraph()
        elif name in ("text:s", "text:tab"):
            slide.text(" ")
        elif name == "text:line-break":
            slide.text("\n")
        elif name == "presentation:notes":
            slide.out = slide.notes
        elif name == "table:table":
            slide.start_table()
        elif name == "table:table-row":
            slide.start_row()
            self._repeats.append(_times(value.get("table:number-rows-repeated", "")))
        elif name in ("table:table-cell", "table:covered-table-cell"):
            slide.start_cell()
            self._repeats.append(_times(value.get("table:number-columns-repeated", "")))
        elif value.get("presentation:class") == "title" and not self._title:
            self._title = 1
            slide.titled = True

    def end(self, name):
        """Says whether there is more to read."""
        slide = self.slide
        if self._title:
            self._title -= 1
            if slide is not None:
                slide.titled = self._title > 0
        if slide is None:
            return True
        if name in ("text:p", "text:h"):
            slide.end_paragraph()
        elif name == "presentation:notes":
            slide.out = slide.lines
        elif name == "table:table":
            slide.end_table()
        elif name == "table:table-row":
            slide.end_row(self._repeats.pop())
        elif name in ("table:table-cell", "table:covered-table-cell"):
            slide.end_cell(self._repeats.pop())
        elif name == "draw:page":
            return self.end_slide()
        return self.end_slide() if slide.full else True


def _odp(package):
    if _locked(package):
        raise Refused("encrypted")
    if "content.xml" not in package:
        raise Refused("another_kind")
    talk, inside = _Odp(), 0                             # `inside`: tags open since something left out began, with it
    with package.open("content.xml") as stream:
        for what, name, value in _started(stream, "office:document-content")[0]:
            if what == TEXT:
                if not inside and talk.slide is not None:
                    talk.slide.text(name, value)
            elif inside:
                inside += 1 if what == START else -1
            elif what == END:
                if not talk.end(name):
                    break
            elif name in _ODP_LEFT_OUT or value.get("presentation:class") in _FRAMES_LEFT_OUT:
                inside = 1
            else:
                talk.start(name, value)
    if not talk.talk:
        raise Refused("another_kind")
    return Record("", talk.parts)


def read(path):
    """The Record of the presentation at `path`, as the head of this file says."""
    try:
        with Package(path) as package:
            main = _first(package, "", "officeDocument")
            return _odp(package) if main is None else _ooxml(package, main)
    except Refused as e:
        return Record(flags=("locked" if e.why == "encrypted" else "unreadable",))
