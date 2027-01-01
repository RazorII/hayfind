"""_reader_process.py: what the tests of the readers' processes share.

  open_wall()    a stand-in for sandbox-exec that starts the program without any rules. No program can be put in a
                 sandbox inside another one with other rules, and the suite runs in one: so the tests of the watch, the
                 known files and the handover use this, and only test_s_reader_wall.py needs the real one
  short_html(s)  open_wall(), and the readers' own copy gives an HTML conversion only `s` seconds
  here(k, path)  what the reader of a mail or a page (k: "eml", "html") makes of a file, in this process: its own code,
                 written and read again as between the two processes. Without the wall, the watch and a process of its own
  readers()      a copy of hayfind's package with readers of the test's own in it, which runner.py then starts
  kind(name)     the kinds.Kind of such a reader
  seconds()      how long the main process looks at some bytes
  small_docx     a small honest .docx; pdf(text) a PDF of one page

Every file is invented. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

from _harness import SRC

from hayfind.readers import child, mail, markup, page  # noqa: E402
from hayfind.readers import kinds as K  # noqa: E402
from hayfind.readers import runner as R  # noqa: E402

OPEN = """#!/bin/sh
shift 2
exec "$@"
"""
WORDS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
TYPES = ('<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
         '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" '
         'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
RELS = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"'
        ' Target="word/document.xml"/></Relationships>')


def zipped(parts):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts:
            z.writestr(name, text)
    return out.getvalue()


def small_docx(text):
    body = '<?xml version="1.0"?><w:document xmlns:w="%s"><w:body><w:p><w:r><w:t>%s</w:t></w:r></w:p></w:body>' \
           '</w:document>' % (WORDS, text)
    return zipped([("[Content_Types].xml", TYPES), ("_rels/.rels", RELS), ("word/document.xml", body)])


def pdf(text):
    """The known PDF with another text, its places counted anew."""
    with mock.patch.object(R, "WORD", text):
        return R._known_pdf()


def tmpdir(case, prefix="ls-rp-"):
    d = Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp")))
    case.addCleanup(shutil.rmtree, str(d), True)
    return d


def patch(case, owner, name, value):
    p = mock.patch.object(owner, name, value)
    p.start()
    case.addCleanup(p.stop)


def open_wall(case):
    """The wall taken away for one test; everything around it stays. Its path, for a test's own child process."""
    p = tmpdir(case) / "open-wall"
    p.write_text(OPEN)
    p.chmod(0o755)
    patch(case, R, "SANDBOX_EXEC", str(p))
    return str(p)


def readers(case, **modules):
    """A copy of the package with `modules` ({name: source}) among its readers; runner.py starts that one."""
    root = tmpdir(case) / "hayfind"
    shutil.copytree(str(Path(SRC) / "hayfind"), str(root), ignore=shutil.ignore_patterns("__pycache__"))
    for name, source in modules.items():
        (root / "readers" / (name + ".py")).write_text(source, encoding="utf-8")
    patch(case, R, "PACKAGE", str(root))
    return root / "readers"


def short_html(case, limit):
    """Each reader's child still is a process of its own, and stops an HTML conversion after `limit` seconds."""
    open_wall(case)
    p = readers(case) / "markup.py"
    line = "HTML_SECONDS = %d " % markup.HTML_SECONDS
    text = p.read_text(encoding="utf-8")
    case.assertEqual(text.count(line), 1)
    p.write_text(text.replace(line, "HTML_SECONDS = %r " % limit), encoding="utf-8")


def here(kind, path):
    out = io.BytesIO()
    child.write_text(out, {"eml": mail, "html": page}[kind].text(str(path)))
    return child.read_text(out.getvalue())


def seconds(case, data, code):
    """The processor time, in seconds, `code` takes for each of `data` ({what: bytes}), where `path` is a file with these
    bytes. In a process of its own, and ended after a minute: nothing else could end a match that takes hours."""
    folder = tmpdir(case)
    for n, d in enumerate(data.values()):
        (folder / ("%d.doc" % n)).write_bytes(d)
    code = ("import sys, time\nsys.path.insert(0, %r)\nfrom hayfind.readers import child, sniff\nfor n in range(%d):\n"
            "    path = %r + '/%%d.doc' %% n\n    with open(path, 'rb') as f:\n        data = f.read()\n"
            "    t = time.process_time()\n    %s\n    print(time.process_time() - t, flush=True)\n"
            % (str(SRC), len(data), str(folder), code))
    try:
        out = subprocess.run([sys.executable, "-I", "-B", "-c", code], stdout=subprocess.PIPE, timeout=60).stdout
    except subprocess.TimeoutExpired as e:
        out = e.stdout or b""
    took = [float(x) for x in out.split()]
    case.assertEqual(len(took), len(data), "no answer for: %s" % (list(data) + [""])[len(took)])
    return dict(zip(data, took))


def kind(module, container=(K.ZIP,), name="sheet"):
    return K.Kind(name, module, False, container, False)
