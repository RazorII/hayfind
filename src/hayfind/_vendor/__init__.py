"""Two libraries of other projects, copied in as they came: xlrd 2.0.2 (old Excel workbooks) and olefile 0.47 (the
container all old Office files share). THIRD-PARTY.md names them and their licences, which are beside them.

Only ``readers/legacy.py`` imports them, in the process of its own that reads one file (readers/runner.py), so a file
made to break them can't reach the rest. Nothing in them is changed or left to fix here: tests/test_s_vendored.py
holds every file's SHA-256.
"""
