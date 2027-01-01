# Contributing

Thanks for helping. Open an issue first for anything bigger than a small fix, so we can agree on the shape before you write it.

| You want to | Start here |
|---|---|
| Fix a bug | a bug report, as [SUPPORT.md](SUPPORT.md) says (what goes in it, and what never does), then a pull request |
| Add a source, a page fetcher, an alert backend or a hook | [docs/contracts.md](docs/contracts.md): a plug-in in a folder your profile names, usually without touching the core |
| Change a model, a revision, a tier or a pin | an issue with measurements first: they change every index |
| Anything else | an issue |

If you work with a coding agent, the repo's [AGENTS.md](AGENTS.md) gives it the rules below.

## Set up

You need a Mac with Apple silicon, the system Python (`xcode-select --install`), [uv](https://docs.astral.sh/uv/) 0.12.22 or later for the venv suite's Python (uv's own CPython 3.14.8, the one CI and `hayfind setup` use; an older uv can't download it), and the three programs hayfind and its tests use:

- **Betterleaks 2.0.3** and **gitleaks 8.30.1**, which scan text for secrets before anything is stored (the collector refuses to store text it can't scan, and the tests pin the positions these versions report). hayfind takes Betterleaks when both are there; a test that needs one skips without it, and `_HAYFIND_TEST_SCANNER=gitleaks` (or `betterleaks`) runs the redaction's tests with that one. Betterleaks comes from [its releases](https://github.com/betterleaks/betterleaks/releases/tag/v2.0.3) or `brew install betterleaks` (`betterleaks version`). For gitleaks take the release archive, as CI does: `gitleaks_8.30.1_darwin_arm64.tar.gz` from [its releases](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1), checked against the SHA-256 in `.github/workflows/test.yml` (`GITLEAKS_SHA256`), with the `gitleaks` binary put on your PATH. `brew install gitleaks` does too while Homebrew's is 8.30.1 (`gitleaks version`).
- **poppler**, for `pdftotext` and `pdfinfo`: `brew install poppler`.

`tests/conftest.py` looks for the three on your PATH, then in Homebrew's folders, and names any it can't find at the top of the test report. The tests run from the checkout, with `src/` on the path: nothing of hayfind is installed.

```
git clone https://github.com/<you>/hayfind
cd hayfind
/usr/bin/python3 -m venv ~/.hayfind-tests/stdlib
~/.hayfind-tests/stdlib/bin/python -m pip install -c scripts/test-constraints.txt pytest
uv venv --managed-python --python 3.14.8 ~/.hayfind-tests/venv
uv pip install --python ~/.hayfind-tests/venv/bin/python -c scripts/test-constraints.txt pytest numpy sqlite-vec
~/.hayfind-tests/venv/bin/python -c 'import sqlite3, sqlite_vec; c = sqlite3.connect(":memory:"); c.enable_load_extension(True); sqlite_vec.load(c); print("sqlite-vec", c.execute("select vec_version()").fetchone()[0])'
STDLIB_PYTHON=~/.hayfind-tests/stdlib/bin/python VENV_PYTHON=~/.hayfind-tests/venv/bin/python \
  scripts/run-tests.sh
```

The last line runs both suites; `--suite stdlib` or `--suite venv` runs one, and `--offline` denies the network. The line before the run is the store check, as CI runs it: a venv test skips when the venv can't load sqlite-vec into SQLite, and `scripts/run-tests.sh` counts a skip as a pass, so without the check a venv that can't load it still shows green.

Keep the environments outside the checkout. `scripts/run-tests.sh` runs every test file in a process of its own, because each file sets the package up for itself when it is imported (a plain `pytest` over the folder stops and says so; `pytest tests/<one file>` works). `tests/conftest.py` gives every process a scratch home under `/tmp`, a test profile made of invented values, fake models, a dry notifier, no launchd and the same machine everywhere (64 GiB of memory, 40 free), and blocks the network for every test not marked `network`, from the moment the test files are imported. No test needs a model, a GPU, the network or your files; the ones that collect text need Betterleaks or gitleaks, and poppler, as above.

There are two suites. The **stdlib** suite (`test_s_*` files, or `SUITE = "stdlib"`) runs on the standard library alone, as `/usr/bin/python3` runs the collector, the scheduler and the readers; every module those import must stay compatible with Python 3.9 and use the standard library only, apart from the two libraries in `src/hayfind/_vendor`. The **venv** suite (`test_v_*` files, or `SUITE = "venv"`) needs the store extra (numpy, sqlite-vec) on the newest Python.

## Ground rules

These keep the repo publishable and everyone's files safe. CI enforces most of them (`tests/test_hygiene.py`, `tests/test_workflows.py`).

- **No real data in the repo, ever.** No documents, mail, notes, transcripts, search logs, databases or vector files, under any name. Fixtures are made at test time, from made-up words; paths use `/Users/example/`, hosts `example.com` or `.test`, and people placeholder names.
- **Nothing leaves the Mac.** Indexing and searching never open a network connection; only `setup` downloads (pinned packages and model weights), and page fetching only when the profile turns it on. A test that needs the network is marked `network`.
- **The collector runs on the system Python.** Everything a reader, the scheduler or collect imports is standard library only and parses as Python 3.9. Two libraries are copied in, xlrd and olefile in `src/hayfind/_vendor`, unchanged and pinned by SHA-256 (`tests/test_s_vendored.py`); only `readers/legacy.py` imports them, in the process of its own that reads one file.
- **Model libraries load inside the function that needs them,** never at import, so every module imports anywhere.
- **Processes start in known modules only.** `tests/test_hygiene.py` lists the modules that start processes; a new one fails the suite. The aim is fewer, not more.
- **Pinned everything.** Models by revision, Python packages by exact version (`pyproject.toml`'s extras, `scripts/test-constraints.txt`), actions by commit. A pin moves in its own pull request, with the test or measurement that shows the new version helps or changes nothing.
- **Nothing touches a live install.** Tests never use your real home, state folder, LaunchAgents or launchctl: every Mac tool a script calls has a stand-in under test (`_HAYFIND_*`, `/usr/bin/false` when unnamed).
- Open text files with `encoding="utf-8"`.

## Pull requests

- CI runs the stdlib suite on `/usr/bin/python3`, the venv suite on the newest Python, and both with the network denied, each in parts side by side (`scripts/run-tests.sh --part K/N`). `ci-ok` is the check that sums them up.
- Say which tests you added, and which existing tests you changed and why.
- Every pull request is reviewed by the maintainer before it merges.

By contributing you agree that your contribution is licensed under the MIT licence, like the rest of the code, or under the Apache License 2.0 if it changes `src/hayfind/voyage_model.py`, which is under that licence (see [THIRD-PARTY.md](THIRD-PARTY.md)). The libraries in `src/hayfind/_vendor` keep their own licences and take no changes here: send those to their projects.

## The real-model gate

CI never loads a real model, so before a release the maintainer runs `scripts/models-local.sh` on a Mac (`scripts/release.sh` runs it before it tags). It installs a wheel into a throwaway home, sets hayfind up there on one tier with that tier's pinned models, and runs the tests in `tests/models/` against the installed `hayfind`: once as they are, once more with the network denied. It passes only when every test ran and passed, none skipped. You can run it on a wheel you built yourself (`uv build --wheel`).

It needs:

- a Mac with Apple silicon;
- uv, with its managed CPython 3.14.8 (`uv python install 3.14.8`);
- the tier's models at their pinned revisions in your Hugging Face cache, and the venv's pinned packages in uv's cache: an earlier `hayfind setup --venv` on that tier leaves both, since the gate never downloads anything;
- Betterleaks or gitleaks, as above, and a Python with pytest in `PYTHON`.

```
PYTHON=~/.hayfind-tests/venv/bin/python scripts/models-local.sh --wheel dist/hayfind-<version>-py3-none-any.whl --tier small
```

`--tier medium` tests the medium tier's model instead (a Mac with 24 GiB of memory or more). The home is a new folder under `/tmp` (or `--home`), and uv's Python, uv's cache and the models go into it as APFS clones. Without `--gpu-lock-dir`, nothing of yours is written: not your install, caches or settings. The gate checks afterwards that your own hayfind is unchanged, and removes the home unless you pass `--keep`.

On a Mac where hayfind already runs, add `--gpu-lock-dir ~/.hayfind/run --share-gpu-lock` (the folder must be there and hold your hayfind's `gpu.lock`; the gate never makes it), so the two never hold a model at the same time. The gate's processes then take your hayfind's GPU lock and write the lock's files in that folder (`gpu.owner.json`, `yield.request`), so while the gate runs your searches may wait and answer busy, and your index's embed may pause; nothing else of yours is written. CI never runs it.

## Releases

The maintainer cuts each release. Every release attaches the wheel `hayfind-X.Y.Z-py3-none-any.whl`, built from the tagged commit. The build backend and everything it pulls in are pinned exactly in `pyproject.toml`, so one commit always builds the same wheel, byte for byte, and the release script checks that the attached wheel holds exactly the tagged commit's code.

## Questions

Ask in [Discussions](https://github.com/RazorII/hayfind/discussions). Security problems go through [SECURITY.md](SECURITY.md), not an issue.
