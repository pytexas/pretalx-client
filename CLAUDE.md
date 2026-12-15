# pretalx

Python client and `pretalx` command line for the review parts of the pretalx API. `README.md` covers usage and the API's limits. `CONTRIBUTING.md` covers the tests, recordings and drift checks. Read `STYLE.md` before writing code, docs or commits, and follow it.

## Commands

- Install: `uv sync`
- Tests: `uv run pytest` (offline). `uv run pytest --run-live tests/contract_test.py` compares live pretalx with the recordings.
- Lint, format, types: `uv run ruff check .`, `uv run ruff format .`, `uv run ty check src`
- Re-record: `uv run python -m tests.record`

## Rules

- Never commit, read or print `.env`. It may hold an API token. Never read the token from the system credential manager, or run `pretalx login` or `logout` for the user.
- Never commit real submission or review data. Recordings must go through `scrub` in `tests/recording.py`.
- Offline tests must not touch the real credential manager (`memory_keyring` in `tests/conftest.py` replaces it).
- Nothing in the tests or the recorder may write to live pretalx.
- Tests use a real `PretalxClient` against `FakePretalx`, not mocks. Take expected values from the recordings instead of hard-coding them, so re-recording doesn't break tests.
- When a command's options or output change, update `README.md` and the skills in `.claude/skills/`, and raise the minimum version in the `pretalx` skill.
- Every pull request bumps the version with `uv run python scripts/version.py bump minor` (a feature) or `bump patch` (anything else). It also sets the plugin's version. See "Versions and releases" in `CONTRIBUTING.md`.
