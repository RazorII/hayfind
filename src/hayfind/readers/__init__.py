"""The built-in source readers."""

# The modules here that hold a reader. registry.discover() loads only these, as every search does that: the
# others are helpers, loaded by whoever reads a file. tests/test_s_registry.py compares the list with the modules.
READER_MODULES = ("apple", "convo", "files", "pages")
