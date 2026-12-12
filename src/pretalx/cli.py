"""Command line for choosing an event, listing its submissions and reviews, and posting reviews."""

import argparse
import datetime as dt
import getpass
import json
import logging
import sys
from collections.abc import Iterable, Sequence
from http import HTTPStatus
from pathlib import Path

from keyring.errors import KeyringError
from pydantic import BaseModel, ValidationError
from requests import RequestException

from .api import BASE_URL, SCORE_ID_HELP, ApiError, PretalxClient, PretalxError
from .config import delete_event, delete_token, find_event, find_token, load_settings, save_event, save_token
from .models import Answer, NamedObject, Resource, Review, Reviewer, ScoreCategory, Submission, SubmissionState, Tag

LOG = logging.getLogger(__name__)


# region Output
def _print(text: str = '') -> None:
    """Print text without control characters, since submitters could use them to send escape codes to the terminal.

    Args:
        text: The text to print.
    """
    print(''.join(c for c in text if c.isprintable() or c in '\n\t'))


def _print_json(data: BaseModel | Iterable[BaseModel]) -> None:
    """Print models as JSON.

    Args:
        data: One model, printed as an object, or several, printed as an array.
    """
    dumped = data.model_dump(mode='json') if isinstance(data, BaseModel) else [m.model_dump(mode='json') for m in data]
    print(json.dumps(dumped, indent=2))


def _print_table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
    """Print rows in aligned columns, followed by how many there are.

    Args:
        headers: Column names.
        rows: The rows, each with a value per column. None is shown as `-`.
    """
    cells = [['-' if v is None else ' '.join(str(v).split()) for v in row] for row in rows]
    widths = [max(map(len, column)) for column in zip(headers, *cells, strict=True)]
    for row in (headers, *cells):
        _print('  '.join(v.ljust(w) for v, w in zip(row, widths, strict=True)).rstrip())
    _print(f'\n{len(cells)} found')


def _name(value: object) -> str | None:
    """Name a linked object.

    Args:
        value: The object if pretalx expanded it, otherwise its ID or None.

    Returns:
        Its name if it has one, otherwise its code or ID. None if there's no object.
    """
    match value:
        case NamedObject() | ScoreCategory():
            return value.name
        case Tag():
            return value.tag
        case None:
            return None
        case _:
            return getattr(value, 'name', None) or getattr(value, 'code', None) or str(value)


def _join_names(values: Iterable[object]) -> str | None:
    """Join the names of linked objects, or return None if there are none."""
    return ', '.join(filter(None, map(_name, values))) or None


def _print_submission(submission: Submission) -> None:
    """Print everything a reviewer needs to judge a submission.

    Args:
        submission: The submission, with its linked objects expanded.
    """
    _print(f'{submission.code}: {submission.title}\n')
    fields = {
        'State': submission.state,
        'Pending state': submission.pending_state,
        'Speakers': _join_names(submission.speakers),
        'Type': _name(submission.submission_type),
        'Track': _name(submission.track),
        'Tags': _join_names(submission.tags),
        'Duration': f'{submission.duration} minutes' if submission.duration else None,
        'Language': submission.content_locale,
        'Mean score': submission.mean_score,
        'Median score': submission.median_score,
    }
    for label, value in fields.items():
        if value is not None:
            _print(f'{label + ":":<15}{value}')

    sections = {
        'Abstract': submission.abstract,
        'Description': submission.description,
        'Notes': submission.notes,
        'Internal notes': submission.internal_notes,
    }
    for answer in submission.answers:
        if isinstance(answer, Answer):
            question = answer.question if isinstance(answer.question, int) else answer.question.question
            sections[f'Question: {question}'] = answer.answer
    sections['Resources'] = '\n'.join(
        f'- {r.description or "Untitled"}: {r.resource}' for r in submission.resources if isinstance(r, Resource)
    )
    for speaker in submission.speakers:
        if not isinstance(speaker, str):
            sections[f'About {_name(speaker)}'] = speaker.biography
    for heading, text in sections.items():
        if text:
            _print(f'\n## {heading}\n\n{text.strip()}')


def _print_review(review: Review) -> None:
    """Print a review with its scores and full text.

    Args:
        review: The review, with its linked objects expanded.
    """
    submission = review.submission
    title = submission if isinstance(submission, str) else f'{submission.code}: {submission.title}'
    _print(f'# Review {review.id} of {title}\n')
    _print(f'Reviewer: {_name(review.user) or "hidden"}')
    _print(f'Score: {"-" if review.score is None else review.score}')
    for score in review.scores:
        if not isinstance(score, int):
            _print(f'  {_name(score.category)}: {score.value}{f" ({score.label})" if score.label else ""}')
    _print(f'\n{(review.text or "(no text)").strip()}\n')


# endregion


# region Commands
def list_submissions(client: PretalxClient, args: argparse.Namespace) -> None:
    """Print a table of submissions.

    Args:
        client: The client to use.
        args: The parsed arguments.
    """
    submissions = client.list_submissions(args.state, args.track, args.type, args.search)
    if args.json:
        _print_json(submissions)
        return
    _print_table(
        ('CODE', 'STATE', 'MEAN', 'TYPE', 'TRACK', 'SPEAKERS', 'TITLE'),
        (
            (s.code, s.state, s.mean_score, _name(s.submission_type), _name(s.track), _join_names(s.speakers), s.title)
            for s in submissions
        ),
    )


def show_submission(client: PretalxClient, args: argparse.Namespace) -> None:
    """Print one submission in full.

    Args:
        client: The client to use.
        args: The parsed arguments.
    """
    submission = client.get_submission(args.code)
    if args.json:
        _print_json(submission)
    else:
        _print_submission(submission)


def list_reviews(client: PretalxClient, args: argparse.Namespace) -> None:
    """Print a table of reviews, or each one in full.

    Args:
        client: The client to use.
        args: The parsed arguments.
    """
    reviews = client.list_reviews(args.submission, args.reviewer, args.state, args.track, args.search)
    if args.json:
        _print_json(reviews)
    elif args.full:
        for review in reviews:
            _print_review(review)
    else:
        _print_table(
            ('ID', 'CODE', 'SCORE', 'REVIEWER', 'REVIEWER CODE', 'TITLE'),
            (
                (
                    r.id,
                    r.submission if isinstance(r.submission, str) else r.submission.code,
                    r.score,
                    _name(r.user),
                    r.user.code if isinstance(r.user, Reviewer) else r.user,
                    None if isinstance(r.submission, str) else r.submission.title,
                )
                for r in reviews
            ),
        )


def list_scores(client: PretalxClient, args: argparse.Namespace) -> None:
    """Print the scores found in existing reviews, with their IDs.

    Args:
        client: The client to use.
        args: The parsed arguments.
    """
    scores = client.find_scores()
    if args.json:
        _print_json(scores)
        return
    _print_table(
        ('ID', 'CATEGORY', 'REQUIRED', 'SCORE', 'LABEL'),
        (
            (
                s.id,
                s.category.name,
                'yes' if s.category.required else 'no',
                s.value,
                s.label,
            )
            for s in scores
        ),
    )
    print(f'\n{SCORE_ID_HELP}', file=sys.stderr)


def post_review(client: PretalxClient, args: argparse.Namespace) -> None:
    """Post a review, or with `--dry-run`, print what would be posted.

    Args:
        client: The client to use.
        args: The parsed arguments.

    Raises:
        PretalxError: There's neither text nor a score to post.
    """
    text = args.text
    if args.text_file:
        text = sys.stdin.read() if args.text_file == '-' else Path(args.text_file).read_text(encoding='utf-8')
    text = (text or '').strip()
    if not (text or args.score):
        msg = 'Nothing to post: give the review a score, some text, or both.'
        raise PretalxError(msg)

    scores = client.resolve_scores(args.score)
    if args.dry_run:
        submission = client.get_submission(args.code)
        _print(f'Would review {submission.code}: {submission.title}')
        _print(f'Score IDs: {", ".join(map(str, scores)) or "none"}')
        _print(f'\n{text or "(no text)"}')
        return

    review = client.create_review(args.code, text, scores)
    if args.json:
        _print_json(review)
    else:
        score = 'no score' if review.score is None else f'score {review.score}'
        _print(f'Posted review {review.id} of {_name(review.submission)}, with {score}.')


def list_events(client: PretalxClient, args: argparse.Namespace) -> None:
    """Print a table of events, marking the current one.

    Args:
        client: The client to use.
        args: The parsed arguments.
    """
    events = client.list_events(args.search)
    if not (args.all or args.search):
        # A server can have hundreds of past events. Private ones are always the user's, so those stay.
        today = dt.datetime.now(dt.UTC).date()
        events = [e for e in events if not e.is_public or e.date_to >= today]
    if args.json:
        _print_json(events)
        return
    current = find_event(args.settings, args.url)
    _print_table(
        ('', 'SLUG', 'FROM', 'TO', 'PUBLIC', 'NAME'),
        (
            ('*' if e.slug == current else '', e.slug, e.date_from, e.date_to, 'yes' if e.is_public else 'no', e.name)
            for e in events
        ),
    )


def use_event(client: PretalxClient, args: argparse.Namespace) -> None:
    """Save the event that later commands use, after checking that it exists.

    Args:
        client: A client for that event.
        args: The parsed arguments.

    Raises:
        PretalxError: The server has no such event, or the token's user can't see it.
        ApiError: pretalx answered with any other error.
    """
    try:
        event = client.get_event()
    except ApiError as e:
        if e.status_code != HTTPStatus.NOT_FOUND:
            raise
        msg = f'No event {client.event!r} that you can see on {args.url}. "pretalx events -q NAME" searches for it.'
        raise PretalxError(msg) from e

    save_event(args.url, event.slug)
    _print(f'Now using {event.slug}: {event.name}')
    if args.settings.get('PRETALX_EVENT'):
        LOG.warning('PRETALX_EVENT is also set, in the environment or a .env file, and is used instead.')
    try:
        next(client.list_submissions(), None)
    except ApiError as e:
        LOG.warning("Your token can't read this event's submissions. %s", e)


def login(args: argparse.Namespace) -> None:
    """Ask for an API token and save it in the OS credential manager.

    Args:
        args: The parsed arguments.

    Raises:
        PretalxError: No token was entered.
    """
    # Reading a pipe lets a password manager's command line supply the token.
    token = (getpass.getpass(f'API token for {args.url}: ') if sys.stdin.isatty() else sys.stdin.read()).strip()
    if not token:
        msg = 'No token entered.'
        raise PretalxError(msg)
    save_token(args.url, token)
    _print(f'Saved the token for {args.url} in your system credential manager.')
    if args.settings.get('PRETALX_TOKEN'):
        LOG.warning('PRETALX_TOKEN is also set, in the environment or a .env file, and is used instead.')
    if not find_event(args.settings, args.url):
        _print('Next, choose an event with "pretalx use-event SLUG". "pretalx events -q NAME" searches for it.')


def logout(args: argparse.Namespace) -> None:
    """Delete the saved API token and event.

    Args:
        args: The parsed arguments.
    """
    # The event goes first, so it's deleted even if the credential manager fails.
    if delete_event(args.url):
        _print(f'Deleted the saved event for {args.url}.')
    deleted = delete_token(args.url)
    _print(f'{"Deleted the" if deleted else "There is no"} saved token for {args.url}.')


# endregion


# region Entry point
def build_parser(settings: dict[str, str]) -> argparse.ArgumentParser:
    """Build the command line parser.

    Args:
        settings: Defaults for options, by environment variable name.

    Returns:
        The parser. Parsed arguments have the settings as `settings`, and the chosen command's function as `func`, or
        as `account_func` if it manages the saved token instead of using pretalx.
    """
    server = argparse.ArgumentParser(add_help=False)
    server.add_argument(
        '--url',
        default=settings.get('PRETALX_URL', BASE_URL),
        help=f'pretalx server. Defaults to $PRETALX_URL, then {BASE_URL}.',
    )

    output = argparse.ArgumentParser(add_help=False, parents=[server])
    output.add_argument('--json', action='store_true', help='Print JSON instead of text.')
    output.add_argument('--verbose', '-v', action='store_true', help='Log requests to stderr.')

    common = argparse.ArgumentParser(add_help=False, parents=[output])
    common.add_argument(
        '--event',
        '-e',
        help='Event slug, such as pytexas-2027. Defaults to $PRETALX_EVENT, then the one saved by "pretalx use-event".',
    )

    filters = argparse.ArgumentParser(add_help=False)
    filters.add_argument(
        '--state',
        '-s',
        action='append',
        default=[],
        type=SubmissionState,
        choices=list(SubmissionState),
        metavar='STATE',
        help=f'Only submissions in this state. Repeat for more than one. One of: {", ".join(SubmissionState)}.',
    )
    filters.add_argument('--track', type=int, metavar='ID', help='Only submissions in the track with this ID.')

    parser = argparse.ArgumentParser(
        prog='pretalx',
        description='Review submissions to a pretalx event.',
        epilog='Run "pretalx login" first, with an API token from the /orga/me page of your pretalx server. Settings can '
        'be environment variables, or go in a .env file in the current directory or one of its parents.',
    )
    parser.set_defaults(settings=settings)
    commands = parser.add_subparsers(title='commands', required=True, metavar='COMMAND')

    command = commands.add_parser(
        'login',
        parents=[server],
        help='Save your API token in the system credential manager.',
        description='Save your API token in the system credential manager. Asks for it, or reads it from a pipe.',
    )
    command.set_defaults(account_func=login)

    command = commands.add_parser('logout', parents=[server], help='Delete your saved API token and event.')
    command.set_defaults(account_func=logout)

    command = commands.add_parser(
        'events',
        parents=[output],
        help='List events.',
        description='List the private events you work on, and all public events that are not over. The current event '
        "is marked with *. pretalx doesn't say which public events are yours.",
    )
    command.set_defaults(func=list_events, event=None, needs_event=False)
    command.add_argument('--search', '-q', help='Only events whose name contains this, including past ones.')
    command.add_argument('--all', '-a', action='store_true', help='Include past public events.')

    command = commands.add_parser('use-event', parents=[server], help='Choose the event that other commands use.')
    command.set_defaults(func=use_event)
    command.add_argument('event', metavar='SLUG', help='Event slug, such as pytexas-2027.')

    command = commands.add_parser('submissions', parents=[filters, common], help='List submissions.')
    command.set_defaults(func=list_submissions)
    command.add_argument('--type', type=int, metavar='ID', help='Only submissions of the type with this ID.')
    command.add_argument('--search', '-q', help='Only submissions whose title or speaker names contain this.')

    command = commands.add_parser('show', parents=[common], help='Show a submission in full.')
    command.set_defaults(func=show_submission)
    command.add_argument('code', help='Submission code.')

    command = commands.add_parser('reviews', parents=[filters, common], help='List reviews.')
    command.set_defaults(func=list_reviews)
    command.add_argument('--submission', '-c', metavar='CODE', help='Only reviews of this submission.')
    command.add_argument('--reviewer', '-r', metavar='CODE', help='Only reviews by the reviewer with this code.')
    command.add_argument('--search', '-q', help='Only reviews whose submission title or reviewer name contains this.')
    command.add_argument('--full', '-f', action='store_true', help='Show each review in full instead of a table.')

    command = commands.add_parser(
        'scores',
        parents=[common],
        help='List the scores used in existing reviews, with their IDs.',
        description=f'List the scores used in existing reviews, with their IDs. {SCORE_ID_HELP}',
    )
    command.set_defaults(func=list_scores)

    command = commands.add_parser('post-review', parents=[common], help='Post a review as yourself.')
    command.set_defaults(func=post_review)
    command.add_argument('code', help='Code of the submission to review.')
    command.add_argument(
        '--score',
        '-s',
        action='append',
        default=[],
        metavar='SCORE',
        help='A score ID, or CATEGORY=SCORE with the score\'s value or label, such as "Relevance=3". '
        'Repeat for each category.',
    )
    text = command.add_mutually_exclusive_group()
    text.add_argument('--text', '-t', help='Review text, as Markdown.')
    text.add_argument('--text-file', '-f', metavar='FILE', help='File to read the review text from, or - for stdin.')
    command.add_argument('--dry-run', '-n', action='store_true', help='Show what would be posted, without posting it.')

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse the command line and run the chosen command.

    Args:
        argv: Command line arguments. None reads them from `sys.argv`.

    Returns:
        The exit code: 0, or 1 if the command failed.
    """
    settings = load_settings()
    parser = build_parser(settings)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format='%(levelname)s: %(message)s')
    logging.getLogger('pretalx').setLevel(logging.DEBUG if getattr(args, 'verbose', False) else logging.WARNING)

    try:
        if account_func := getattr(args, 'account_func', None):
            account_func(args)
            return 0

        event = args.event or find_event(settings, args.url)
        if not event and getattr(args, 'needs_event', True):
            parser.error('no event chosen: run "pretalx use-event SLUG", or use --event')
        # The token has no option, so that it doesn't end up in shell history or process listings.
        if not (token := find_token(settings, args.url)):
            parser.error(f'no API token for {args.url}: run "pretalx login", or set PRETALX_TOKEN')
        args.func(PretalxClient(event, token, args.url), args)
    except (PretalxError, RequestException, ValidationError, KeyringError, OSError) as e:
        LOG.debug('Command failed', exc_info=True)
        print(f'Error: {e}', file=sys.stderr)
        return 1
    return 0


# endregion
