# pretalx

Python client and command line for reviewing submissions with the [pretalx API](https://docs.pretalx.org/api/). It lists submissions and reviews, shows a submission in full, and posts reviews.

## Setup

Needs Python 3.13 or later and [uv](https://docs.astral.sh/uv/).

```bash
uv tool install git+https://github.com/pytexas/pretalx-client
```

Later, `uv tool upgrade pretalx` gets the newest version, and `pretalx --version` shows which one you have. [Releases](https://github.com/pytexas/pretalx-client/releases) list what changed.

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

`pretalx status` checks that it all works. It shows the server's pretalx and API versions, whether your token is accepted, where the token and event come from, and whether the token can list the event's submissions and reviews. pretalx [doesn't say whose token it is](#limits-of-the-pretalx-api).

### Environment variables

These override what's saved. They can also go in a `.env` file, in the current directory or one of its parents; copy `.env.example` to start one. Environment variables win over the file.

- `PRETALX_URL`: the server's address, if it isn't `https://pretalx.com`. `--url` overrides it.
- `PRETALX_EVENT`: the event's slug. `--event` overrides it.
- `PRETALX_TOKEN`: an API token, for systems with no credential manager, such as CI. In `.env` it's stored in plain text, so prefer `pretalx login`.

**Never commit `.env`.** Git ignores it, and a pre-commit hook and CI reject it. If a token does get out, revoke it on the page where you made it.

The credential manager protects the token on disk and in backups, but not from other programs you run: on macOS, for example, other scripts run by the same Python may be able to read it without asking.

## Command line

```bash
pretalx status                                  # check your token, and what it can read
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

Commands that list or show things take `--json`, and `pretalx COMMAND --help` lists the rest. The JSON also has each speaker's picture as `avatar_url`, if the event asks for one. Speakers' and reviewers' email addresses are never printed.

### Logging

All output goes through Python's `logging`. Results go to stdout, and errors, warnings and other loggers go to stderr, so you can still pipe results. If pretalx limits your requests, the command says so on stderr and waits.

| Option              | Sets                                                                                         | Default                         |
| ------------------- | -------------------------------------------------------------------------------------------- | ------------------------------- |
| `--log-cli-level`   | Lowest level shown from the command itself, `pretalx.cli`. Above `INFO`, results are hidden. | `INFO`                          |
| `--log-cli-format`  | Format of what's shown                                                                       | The message only                |
| `--logger`          | More loggers to show, as one or more `NAME=LEVEL` pairs. `root` is all of them.              | None                            |
| `--log-file-path`   | File to add logs to                                                                          | No file                         |
| `--log-file-level`  | Lowest level written to the file, from every logger                                          | `INFO`                          |
| `--log-file-format` | Format of the file                                                                           | Time, level, logger and message |

```bash
pretalx reviews --logger pretalx=DEBUG urllib3=DEBUG
pretalx reviews --log-file-path pretalx.log --log-file-level DEBUG
```

`--logger` takes every value that follows it, so put a submission code or event slug first: `pretalx show ABC123 --logger pretalx=DEBUG`. Setting a parent such as `pretalx` or `root` never hides results or rate limit waits. To hide only the waits, use `--logger pretalx.api=ERROR`. `--log-cli-level ERROR` hides both.

**A log file holds whatever the command shows, including private reviews.** New ones can only be read by you, and Git ignores `*.log` in this repo.

### Posting reviews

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

- **It doesn't say whose token you're using.** Nor does it give the token's name, expiry date, events, permissions or API version. Tokens are managed on the `/orga/me` page. `pretalx status` finds out what the token can list by trying, and can't check whether it may post reviews. The API version it shows is the server's current one, and your token may be set to another.
- **It doesn't say which events are yours.** It lists every public event on the server, plus the private ones you work on. `pretalx events` marks which are public, and `use-event` warns if your token can't read the event's submissions.
- **Scores have no endpoint.** pretalx takes score IDs, but the API only shows them on existing reviews. `pretalx scores` and `CATEGORY=SCORE` therefore only know scores someone has already given. For any other, pass the ID: in the web review form, it's the `value` of the score's radio button.
- **Required score categories aren't always enforced.** Newer pretalx versions reject a review that lacks a score in one, as the web form does. Older versions accept it.
- **Listing reviews can be forbidden.** Organisers can always do it. Reviewers can only when the review phase lets them "always" see other reviews. Posting still works, with score IDs.
- **Anonymous review phases block the API** for people who are only reviewers.
- **Posting needs an open review phase**, the reviewer role, and a submission in the `submitted` state. You can review each submission once.
- **Review questions aren't supported.** If your event has custom fields for reviewers, answer them on the website.

## Claude Code skills

The `pretalx` plugin gives Claude Code three skills: `pretalx` answers questions about submissions and reviews, and `review-submissions` helps you write reviews, asking before it posts each one. `/review-queue` works through the submissions you haven't reviewed, tutorials first, one at a time: it hides the speaker, gives its take on PyTexas's review questions, and offers two draft reviews to pick from. Add the event or tracks to skip after it, such as `/review-queue pytexas-2027 skip the leadership summit`. From the plugin, it's `/pretalx:review-queue`. To install it from this repo's plugin marketplace:

```bash
claude plugin marketplace add pytexas/pretalx-client
claude plugin install pretalx@pytexas-pretalx
```

The skills install the `pretalx` command if it's missing, but you need to run `pretalx login` yourself. If you work in a clone of this repo, Claude Code finds the skills without the plugin.

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) covers setup, how the tests play back recorded responses, and the checks against live pretalx.

## License

[MIT](LICENSE)
