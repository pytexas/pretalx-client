# pretalx

Python client and command line for reviewing submissions with the [pretalx API](https://docs.pretalx.org/api/). It lists submissions and reviews, shows a submission in full, and posts reviews.

## Setup

Needs Python 3.13 or later and [uv](https://docs.astral.sh/uv/).

```bash
uv tool install .
```

Create an API token at <https://pretalx.com/orga/me>, limited to your event. It needs read access to submissions and reviews, plus create access to reviews if you want to post them. Then save it:

```bash
pretalx login
```

This asks for the token and keeps it in your system's credential manager: Keychain on macOS, Credential Locker on Windows, or the Secret Service (such as GNOME Keyring) on Linux. A token is only used for the server it was saved for. `pretalx login` also reads from a pipe, to take the token from a password manager.

Then choose the event to work on:

```bash
pretalx events -q pytexas        # find its slug
pretalx use-event pytexas-2027   # use it from now on
```

Run `use-event` again to change events, or pass `--event` to use another one once. The choice is saved per server, in a small state file. `pretalx logout` deletes both the token and the event.

### Environment variables

These override what's saved. They can also go in a `.env` file, in the current directory or one of its parents; copy `.env.example` to start one. Environment variables win over the file.

- `PRETALX_URL`: the server's address, if it isn't `https://pretalx.com`. `--url` overrides it.
- `PRETALX_EVENT`: the event's slug. `--event` overrides it.
- `PRETALX_TOKEN`: an API token, for systems with no credential manager, such as CI. In `.env` it's stored in plain text, so prefer `pretalx login`.

**Never commit `.env`.** Git ignores it, and a pre-commit hook and CI reject it. If a token does get out, revoke it on the page where you made it.

The credential manager protects the token on disk and in backups, but not from other programs you run: on macOS, for example, other scripts run by the same Python may be able to read it without asking.

## Command line

```bash
pretalx events                                  # your private events, and current and upcoming public ones
pretalx submissions --state submitted           # list submissions
pretalx submissions -q asyncio                  # search titles and speaker names
pretalx show ABC123                             # one submission in full
pretalx reviews --submission ABC123 --full      # its reviews, with their text
pretalx reviews --reviewer XYZ789               # one person's reviews
pretalx scores                                  # scores you can give, with their IDs
pretalx post-review ABC123 -s "Relevance=3" -f review.md --dry-run
pretalx post-review ABC123 -s "Relevance=3" -f review.md
```

Commands that list or show things take `--json`, and `pretalx COMMAND --help` lists the rest. Speakers' and reviewers' email addresses are never printed.

`post-review` posts straight away, as the token's user. Use `--dry-run` first to check the submission's title, the scores and the text.

## Python

```python
from pretalx import PretalxClient, SubmissionState

client = PretalxClient('pytexas-2027', token)
for submission in client.list_submissions([SubmissionState.SUBMITTED]):
    print(submission.code, submission.title)

client.create_review('ABC123', 'Great fit.', client.resolve_scores(['Relevance=3']))
```

## Limits of the pretalx API

- **It doesn't say which events are yours.** It lists every public event on the server, plus the private ones you work on. `pretalx events` marks which are public, and `use-event` warns if your token can't read the event's submissions.
- **Scores have no endpoint.** pretalx takes score IDs, but the API only shows them on existing reviews. `pretalx scores` and `CATEGORY=SCORE` therefore only know scores someone has already given. For any other, pass the ID: in the web review form, it's the `value` of the score's radio button.
- **Required score categories aren't enforced.** The web form insists on them, but the API accepts a review without them.
- **Listing reviews can be forbidden.** Organisers can always do it. Reviewers can only when the review phase lets them "always" see other reviews. Posting still works, with score IDs.
- **Anonymous review phases block the API** for people who are only reviewers.
- **Posting needs an open review phase**, the reviewer role, and a submission in the `submitted` state. You can review each submission once.
- **Review questions aren't supported.** If your event has custom fields for reviewers, answer them on the website.

## Claude Code skills

In this repo, Claude Code can use two skills: `pretalx` answers questions about submissions and reviews, and `review-submissions` helps you write reviews, asking before it posts each one.

## Development

```bash
uv sync
uv run pre-commit install
uv run pytest
uv run ruff check . && uv run ruff format .
uv run ty check src
```

### Recorded responses

Tests run the real client against a fake pretalx on localhost (`tests/fake.py`) that plays back the responses in `tests/recordings/`, so they need no token or network:

| File           | Contents                                                         | Recorded from                             |
| -------------- | ---------------------------------------------------------------- | ----------------------------------------- |
| `public.json`  | Events and submissions                                                   | DemoCon, pretalx.com's demo event         |
| `private.json` | Reviews, and a submission as its reviewers see it                | A PyTexas event, with a token             |
| `posted.json`  | The answer to posting a review                                   | Hand-written, since recording it would post a review |
| `schema.json`  | The parts of pretalx's published API schema that the client uses | docs.pretalx.org                          |

`uv run python -m tests.record` records them again. It only reads from pretalx, and without a token it leaves `private.json` alone. Your event needs at least three submissions and three reviews, and a token that may list reviews.

Every recorded value is replaced with a made-up one, including scores, states and IDs. Only the structure is real: field names, types, nulls, booleans and how many items there are. Still, read the diff before you commit it.

### Drift checks

`uv run pytest --run-live tests/contract_test.py` makes the recorded calls against live pretalx, and reports fields that were added, removed or changed type. The check on reviews is skipped without a token and an event. The other checks need no token, and also run in CI every week (`.github/workflows/drift.yml`).

When one fails, update the models if they use the field, then record again.

pretalx leaves out fields that an event's CFP doesn't use or that your role can't see. The check on reviews can therefore fail for an event or a token unlike the recorded ones, without pretalx having changed.

## License

[MIT](LICENSE)
