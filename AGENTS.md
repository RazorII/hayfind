# AGENTS.md

You're helping someone contribute to hayfind: private search over what is on a Mac (files, Claude Code conversations, Apple Notes and Reminders), indexed on the Mac by a background job and searched from the command line. Read [CONTRIBUTING.md](CONTRIBUTING.md) in full before you change anything, and [docs/contracts.md](docs/contracts.md) for the part you touch.

## Route the request

| The person wants to | Read and follow |
|---|---|
| Add a source, a page fetcher, an alert backend, a status or setup hook | [docs/contracts.md](docs/contracts.md) (the reader contract and the profile's plug-ins) |
| Change the index's tables | [docs/schema-v2.sql](docs/schema-v2.sql) and `hayfind migrate`: a change is a migration |
| Change the README or a page in `docs/` | The README is the short way in; setup, searching and settings are in [docs/usage.md](docs/usage.md), the tiers in [docs/models.md](docs/models.md), upgrades in [docs/upgrading.md](docs/upgrading.md) and the plans in [docs/planned.md](docs/planned.md). The README's text between the `pypi:N` markers is also PyPI's project page, so keep the markers. |
| Anything else | [CONTRIBUTING.md](CONTRIBUTING.md) |

## Stop and check with the person

- Any change to a model, a model revision, a tier, a package pin or an action pin: these change every index or every CI run, so they need a test or a measurement first.
- Any change to what is never indexed (the deny lists), to the redaction of secrets, or to what may go over the network.
- Any test or CI failure you can't explain.

## Never

- Commit real data of any kind: documents, mail, notes, transcripts, search logs, databases, vector files. Fixtures are made at test time from made-up words, with placeholder names, `/Users/example/` and `example.com`.
- Make indexing or searching open a network connection, or add telemetry.
- Import a model library at module level, or a third-party package anywhere the system Python runs (readers, the scheduler, collect). The two libraries in `src/hayfind/_vendor` are the exception: only `readers/legacy.py` imports them, in the process of its own that reads one file, and they stay byte for byte as they came.
- Run a test, the command line or setup against the person's real home, state folder or LaunchAgents, or run `launchctl` or `tmutil` from a test.
- Push, tag, release or publish anything. The person and the maintainer do that.

## Run the tests

```
STDLIB_PYTHON=<a /usr/bin/python3 venv with pytest> VENV_PYTHON=<a Python 3.14 venv with pytest, numpy, sqlite-vec> \
  scripts/run-tests.sh
```

CONTRIBUTING.md says how to make the two environments and install Betterleaks 2.0.3, gitleaks 8.30.1 and poppler, which the collector's tests need. The suite runs on fake models and needs no network. A skip isn't a pass: say which tests skipped and why.
