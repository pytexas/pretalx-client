# Contributing

## Setup

You need [uv](https://docs.astral.sh/uv/), but no pretalx account or token: the tests run offline.

```bash
uv sync
uv run pre-commit install
```

Before you open a pull request, run what CI runs:

```bash
uv run ruff check .
uv run ruff format .
uv run ty check src
uv run pytest
```

Follow the [style guide](STYLE.md), and add tests for what you change. If a command's options or output change, update `README.md` and the skills in `.claude/skills/` too.

## Claude Code plugin

`.claude-plugin/` holds the plugin and the marketplace that lists it. The plugin loads the skills from `.claude/skills/`, so there's only one copy of them. `plugin.json` has the same version as the package, so every merge to `main` is an update for people who installed the plugin. See [Versions and releases](#versions-and-releases).

The skills run the installed `pretalx`, not your working copy. To make them the same, run `uv tool install --editable .`.

After changing the plugin or a skill, check them:

```bash
claude plugin validate .
```

Its warnings about the missing icon, and about `CLAUDE.md`, are expected.

## Versions and releases

The version is in `pyproject.toml`, and `uv.lock` and `.claude-plugin/plugin.json` repeat it. It follows SemVer, starting at 0.x: a feature bumps the minor version, and a fix, chore or docs change bumps the patch version.

Every pull request bumps it, even one that only changes a skill, because the plugin only updates when its version changes. Bump all three files at once with:

```bash
uv run python scripts/version.py bump minor
```

- **The `Version` workflow** runs `scripts/version.py check` on every pull request. It fails unless `uv.lock` is up to date, the plugin has the package's version, and the version is greater than `main`'s and the base branch's. A pull request stacked on another bumps past that one. If another pull request merges first with the same version, merge `main` in and bump again.
- **The `Release` workflow** runs on each push to `main`. It tags the merge `v<version>` and creates a GitHub Release with notes from the merged pull requests. If the tag already exists, it fails rather than moving it.
- **The skills' minimum version:** the `pretalx` skill says which version of the command it needs. When a command's options or output change, raise it to the new version, so Claude upgrades an older install first.

## Keep private data out

Submissions, reviews and API tokens are confidential, and this repo is public.

- Never commit a token or a `.env` file. Save your token with `pretalx login`.
- Never paste real submissions, reviews or speaker details into code, tests, issues or pull requests. That includes output from `pretalx` commands, and log files made with `--log-file-path`.
- Only commit responses recorded with `tests.record`, which replaces the real values.

## How the tests work

There are two kinds, and both use the real `PretalxClient`:

|                  | Playback tests                                     | Live tests                                       |
| ---------------- | -------------------------------------------------- | ------------------------------------------------ |
| Question         | Does our code work?                                | Does pretalx still behave as recorded?           |
| Talks to         | A fake pretalx on localhost                        | pretalx.com and docs.pretalx.org                 |
| Run with         | `uv run pytest`                                    | `uv run pytest --run-live`, which runs both kinds |
| Needs a token    | No                                                 | Only to check reviews                            |
| In CI            | On every pull request                              | Weekly, without a token                          |
| Files            | Every `*_test.py` except `contract_test.py`        | `contract_test.py`                               |

### Playback tests

`FakePretalx` (`tests/fake.py`) is a small web server that answers requests with the responses in `tests/recordings/`. Fixtures in `tests/conftest.py` set it up:

- `fake` is the server. `fake.requests` lists what it received, and `fake.answer_next(status, body)` makes it give a different answer once, such as an error.
- `client` is a `PretalxClient` connected to it.
- `cli_env` points the command line at it, for tests that call `main([...])`.

Offline tests can't reach the internet, your credential manager or your saved event. A request with no recording fails the test.

Take expected values from the recordings instead of writing them out, so tests still pass after someone records again. The recordings depend on the event too: pretalx leaves out fields its CFP doesn't use, so don't assume an optional field is there.

### Live tests

These make the recorded calls again and compare the structure of the answers: fields added, removed or changed type. Values aren't compared, and failure messages never show them. They're marked `live`, and skipped without `--run-live`. The one that checks reviews is also marked `needs_token`, and skipped unless you've run `pretalx login` and `pretalx use-event`.

To run only these, and see why any were skipped:

```bash
uv run pytest --run-live tests/contract_test.py -rs
```

Live tests must only read from pretalx.

## Recordings

| File           | Contents                                                         | Recorded from                                        |
| -------------- | ---------------------------------------------------------------- | ---------------------------------------------------- |
| `public.json`  | The server's versions, events and submissions                    | DemoCon, pretalx.com's demo event                    |
| `private.json` | Reviews, and a submission as its reviewers see it                | A PyTexas event, with a token                        |
| `posted.json`  | The answer to posting a review                                   | Hand-written, since recording it would post a review |
| `schema.json`  | The parts of pretalx's published API schema that the client uses | docs.pretalx.org                                     |

To record them all again:

```bash
uv run python -m tests.record
```

This only reads from pretalx. Without a token it leaves `private.json` alone. With one, your current event needs at least three reviews, and your token must be allowed to list them.

The recorder replaces every value with a made-up one, including scores, states and IDs. Only the structure is real: field names, nulls, booleans and how many items there are. Still, read the diff before you commit it.

### Recording a new request

1. Add the call to `make_public_calls` in `tests/recording.py`, or to `make_private_calls` if it needs a token. It must only read.
2. If it's a new endpoint, add it to `OPERATIONS` in `tests/schema.py`, and any new objects to `EXPANDED`.
3. Record again, and check the diff.

## When a drift check fails

1. Read which fields changed. A failure in the reviews check may only mean that your event or role differs from the recorded one, since pretalx leaves out fields the CFP doesn't use or you can't see.
2. If the client uses a changed field, update `src/pretalx/models.py` and the code that reads it.
3. Record again, run `uv run pytest`, and commit the recordings with the fix.
