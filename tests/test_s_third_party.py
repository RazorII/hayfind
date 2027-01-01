"""test_s_third_party.py: the code hayfind takes from other projects carries their licences, byte for byte.

    scripts/run-tests.sh test_s_third_party

THIRD-PARTY.md, which the wheel carries beside LICENSE, holds two other projects' licences in full, and each is
pinned here by its bytes, so an edit can't change a licence text by accident:

* gitleaks' MIT licence, for the rules ``gitleaks_rules.py`` and ``redact_rules.py`` adapt;
* voyage-4-nano's NOTICE file and its Apache License 2.0 (LICENSE.txt), as its model repository has them at the
  revision ``voyage_model.py`` was copied from: the git blob ids are the repository's own, and the licence is
  followed only by the file's last newline.

The licences of the two libraries in _vendor are files of their own beside them; test_s_vendored.py pins those.

The package's licence expression names every licence, pyproject.toml's license-files names every file, and every
source file whose SPDX line names a licence other than MIT is named in THIRD-PARTY.md and in README.md's Licence
section, at the revision its own header gives.

Checks of files only a work tree has skip in a deploy. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import hashlib
import re
import unittest

from _harness import PKG, ROOT, WORK_TREE  # noqa: E402  (refuses a real HOME; puts the package on sys.path)

THIRD_PARTY = ROOT / "THIRD-PARTY.md"
PYPROJECT = ROOT / "pyproject.toml"
README = ROOT / "README.md"

GITLEAKS_HEADING = "## gitleaks\n"
VOYAGE_HEADING = "## voyage-4-nano's model class\n"
NOTICE_OPEN = "The repository's NOTICE file:\n\n```text\n"
FENCE_CLOSE = "\n```\n"
# gitleaks' MIT licence as THIRD-PARTY.md has carried it since the first release: from "MIT License" to the line
# "SOFTWARE." and its newline.
GITLEAKS_SHA256 = "e3884b252b3bfc045e55be43a34d1e80da070bc6f804ac95bf4660e97d62ebc6"
# voyage-4-nano's NOTICE.txt and LICENSE.txt at the revision below, by the git blob ids of its repository's listing.
VOYAGE_REVISION = "433ece5e27a1611e9360dd7134ecaaf79fb3681d"
NOTICE_BLOB = "d45215e2db34e34fe6a0ff607b6c54a8e401ae62"
NOTICE_SHA256 = "f30cf8ced2476cbd4ddea495156f33deaf1c2245c5bed0ea46dab895c3aa59d5"
LICENSE_BLOB = "e0f17ca09f4932d4372b310126f4e2159d8c89a9"
LICENSE_SHA256 = "6128fb091df68c86035ebf80fde97956e9126c47ad90c19631f34cd98afbfe6c"
# xlrd: BSD-3-Clause, and David Giffin's, which the SPDX list has no identifier for. olefile: BSD-2-Clause, and the
# Python Imaging Library's, which is MIT-CMU.
LICENCES = "MIT AND Apache-2.0 AND BSD-3-Clause AND BSD-2-Clause AND MIT-CMU AND LicenseRef-xlrd-Giffin"
LICENCE_FILES = ["LICENSE", "THIRD-PARTY.md", "src/hayfind/_vendor/xlrd/LICENSE",
                 "src/hayfind/_vendor/olefile/LICENSE.txt"]
SPDX = re.compile(r"^# SPDX-License-Identifier: (\S+)$", re.M)


def blob_id(data):
    """git's blob id of these bytes."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def section(text, heading, end=None):
    """The text from just after heading to the next heading named end (or the file's end)."""
    start = text.index(heading) + len(heading)
    return text[start:text.index(end, start)] if end else text[start:]


@unittest.skipUnless(WORK_TREE, "THIRD-PARTY.md, pyproject.toml and README.md are in a work tree only")
class TestThirdParty(unittest.TestCase):

    def setUp(self):
        self.text = THIRD_PARTY.read_bytes().decode("utf-8")

    def test_the_file_is_ascii_with_unix_lines_and_one_last_newline(self):
        data = THIRD_PARTY.read_bytes()
        self.assertEqual(data.decode("ascii"), self.text)
        self.assertNotIn(b"\r", data)
        self.assertTrue(data.endswith(b".\n") and not data.endswith(b"\n\n"))

    def test_gitleaks_licence_is_unchanged(self):
        part = section(self.text, GITLEAKS_HEADING, "\n" + VOYAGE_HEADING)
        self.assertEqual(part.count("MIT License\n"), 1)
        licence = part[part.index("MIT License\n"):]
        self.assertEqual(sha256(licence.encode("ascii")), GITLEAKS_SHA256)
        for name in ("gitleaks_rules.py", "redact_rules.py"):
            self.assertIn("`src/hayfind/%s`" % name, part)
            self.assertTrue((PKG / name).is_file())

    def test_voyage_notice_is_the_repositorys_own(self):
        part = section(self.text, VOYAGE_HEADING)
        self.assertEqual(part.count(NOTICE_OPEN), 1)
        notice = section(part, NOTICE_OPEN, FENCE_CLOSE).encode("ascii")
        self.assertEqual(blob_id(notice), NOTICE_BLOB)
        self.assertEqual(sha256(notice), NOTICE_SHA256)

    def test_voyage_licence_is_the_repositorys_own_and_ends_the_file(self):
        part = section(self.text, VOYAGE_HEADING)
        after = section(part, NOTICE_OPEN)
        licence = after[after.index(FENCE_CLOSE) + len(FENCE_CLOSE):]
        self.assertTrue(licence.endswith("\n"))
        data = licence[:-1].encode("ascii")            # the file's own last newline isn't the licence's
        self.assertEqual(blob_id(data), LICENSE_BLOB)
        self.assertEqual(sha256(data), LICENSE_SHA256)
        self.assertIn("Apache License\n                           Version 2.0, January 2004", licence)

    def test_the_package_names_every_licence_and_carries_every_file(self):
        text = PYPROJECT.read_text(encoding="utf-8")
        project = section(text, "[project]\n", "\n[")
        self.assertEqual(re.findall(r"^license = .*$", project, re.M), ['license = "%s"' % LICENCES])
        files = re.findall(r"^license-files = \[(.*)\]$", project, re.M)
        self.assertEqual(len(files), 1)
        self.assertEqual(re.findall(r'"([^"]*)"', files[0]), LICENCE_FILES)
        for name in LICENCE_FILES:
            self.assertTrue((ROOT / name).is_file(), name)

    def test_a_source_file_under_another_licence_is_named_with_its_revision(self):
        licence_section = section(README.read_text(encoding="utf-8"), "## Licence\n")
        found = []
        for path in sorted(PKG.rglob("*.py")):
            head = "\n".join(path.read_text(encoding="utf-8").splitlines()[:10])
            ids = SPDX.findall(head)
            if not ids or ids == ["MIT"]:
                continue
            rel = path.relative_to(ROOT).as_posix()
            found.append((rel, ids))
            self.assertEqual(ids, ["Apache-2.0"], rel)
            self.assertIn("`%s`" % rel, self.text, rel)
            self.assertIn("`%s`" % rel, licence_section, rel)
            revisions = re.findall(r"\b[0-9a-f]{40}\b", head)
            self.assertTrue(revisions, rel)
            for rev in revisions:
                self.assertIn(rev, self.text, rel)
        self.assertEqual(found, [("src/hayfind/voyage_model.py", ["Apache-2.0"])])
        self.assertIn(VOYAGE_REVISION, self.text)


if __name__ == "__main__":
    unittest.main()
