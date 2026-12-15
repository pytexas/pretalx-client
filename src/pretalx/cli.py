"""Command line for choosing an event, listing its submissions and reviews, and posting reviews."""

import argparse
import datetime as dt
import getpass
import json
import logging
import os
import sys
from collections.abc import Iterable, Iterator, Sequence
from http import HTTPStatus
from importlib.metadata import version
from pathlib import Path

from keyring.errors import KeyringError
from pydantic import BaseModel, ValidationError
from requests import RequestException

from .api import BASE_URL, SCORE_ID_HELP, ApiError, PretalxClient, PretalxError
from .config import delete_event, delete_token, find_event, find_token, load_settings, save_event, save_token
from .log import add_logging_options, log_to_outputs
from .models import (
    AccessReport,
    Answer,
    NamedObject,
    Resource,
    Review,
    Reviewer,
    ScoreCategory,
    Submission,
    SubmissionState,
    Tag,
)

LOG = logging.getLogger(__name__)

# region Constants
TOKEN_SOURCES = {
    'PRETALX_TOKEN': 'PRETALX_TOKEN, in the environment or a .env file',
    'credential manager': 'your system credential manager',
}
NOT_EXPOSED = (
    "pretalx's API doesn't say whose token this is, when it expires, which events it covers, or whether it can post "
    'reviews.'
)
# endregion


# region Output
def _show_json(data: BaseModel | Iterable[BaseModel]) -> None:
    """Show models as JSON.

    Args:
        data: One model, shown as an object, or several, shown as an array.
    """
    dumped = data.model_dump(mode='json') if isinstance(data, BaseModel) else [m.model_dump(mode='json') for m in data]
    LOG.info(json.dumps(dumped, indent=2))


def _show_table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
    """Show rows in aligned columns, followed by how many there are.

    Args:
        headers: Column names.
        rows: The rows, each with a value per column. None is shown as `-`.
    """
    cells = [['-' if v is None else ' '.join(str(v).split()) for v in row] for row in rows]
    widths = [max(map(len, column)) for column in zip(headers, *cells, strict=True)]
    lines = ['  '.join(v.ljust(w) for v, w in zip(row, widths, strict=True)).rstrip() for row in (headers, *cells)]
    LOG.info('%s\n\n%d found', '\n'.join(lines), len(cells))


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


def _show_submission(submission: Submission) -> None:
    """Show everything a reviewer needs to judge a submission.

    Args:
        submission: The submission, with its linked objects expanded.
    """
    LOG.info('%s: %s\n', submission.code, submission.title)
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
            LOG.info('%-15s%s', f'{label}:', value)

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
            LOG.info('\n## %s\n\n%s', heading, text.strip())


def _show_review(review: Review) -> None:
    """Show a review with its scores and full text.

    Args:
        review: The review, with its linked objects expanded.
    """
    submission = review.submission
    title = submission if isinstance(submission, str) else f'{submission.code}: {submission.title}'
    LOG.info('# Review %d of %s\n', review.id, title)
    LOG.info('Reviewer: %s', _name(review.user) or 'hidden')
    LOG.info('Score: %s', '-' if review.score is None else review.score)
    for score in review.scores:
        if not isinstance(score, int):
            LOG.info('  %s: %s%s', _name(score.category), score.value, f' ({score.label})' if score.label else '')
    LOG.info('\n%s\n', (review.text or '(no text)').strip())


# endregion


# region Commands
def list_submissions(client: PretalxClient, args: argparse.Namespace) -> None:
    """Show a table of submissions.

    Args:
        client: The client to use.
        args: The parsed arguments.
    """
    submissions = client.list_submissions(args.state, args.track, args.type, args.search)
    if args.json:
        _show_json(submissions)
        return
    _show_table(
        ('CODE', 'STATE', 'MEAN', 'TYPE', 'TRACK', 'SPEAKERS', 'TITLE'),
        (
            (s.code, s.state, s.mean_score, _name(s.submission_type), _name(s.track), _join_names(s.speakers), s.title)
            for s in submissions
        ),
    )


def show_submission(client: PretalxClient, args: argparse.Namespace) -> None:
    """Show one submission in full.

    Args:
        client: The client to use.
        args: The parsed arguments.
    """
    submission = client.get_submission(args.code)
    if args.json:
        _show_json(submission)
    else:
        _show_submission(submission)


def list_reviews(client: PretalxClient, args: argparse.Namespace) -> None:
    """Show a table of reviews, or each one in full.

    Args:
        client: The client to use.
        args: The parsed arguments.
    """
    reviews = client.list_reviews(args.submission, args.reviewer, args.state, args.track, args.search)
    if args.json:
        _show_json(reviews)
    elif args.full:
        for review in reviews:
            _show_review(review)
    else:
        _show_table(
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
    """Show the scores found in existing reviews, with their IDs.

    Args:
        client: The client to use.
        args: The parsed arguments.
    """
    scores = client.find_scores()
    if args.json:
        _show_json(scores)
        return
    _show_table(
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
    LOG.info('\n%s', SCORE_ID_HELP)


def post_review(client: PretalxClient, args: argparse.Namespace) -> None:
    """Post a review, or with `--dry-run`, show what would be posted.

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
        LOG.info('Would review %s: %s', submission.code, submission.title)
        LOG.info('Score IDs: %s', ', '.join(map(str, scores)) or 'none')
        LOG.info('\n%s', text or '(no text)')
        return

    review = client.create_review(args.code, text, scores)
    if args.json:
        _show_json(review)
    else:
        score = 'no score' if review.score is None else f'score {review.score}'
        LOG.info('Posted review %d of %s, with %s.', review.id, _name(review.submission), score)


def list_events(client: PretalxClient, args: argparse.Namespace) -> None:
    """Show a table of events, marking the current one.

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
        _show_json(events)
        return
    current = find_event(args.settings, args.url)
    _show_table(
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
    LOG.info('Now using %s: %s', event.slug, event.name)
    if args.settings.get('PRETALX_EVENT'):
        LOG.warning('PRETALX_EVENT is also set, in the environment or a .env file, and is used instead.')
    try:
        next(client.list_submissions(), None)
    except ApiError as e:
        LOG.warning("Your token can't read this event's submissions. %s", e)


def _can_list(items: Iterator[BaseModel]) -> bool:
    """Check whether the token may read a list, by requesting its first page.

    Args:
        items: The list, not yet requested.

    Returns:
        Whether pretalx allowed it.

    Raises:
        ApiError: pretalx answered with an error other than a refusal.
    """
    try:
        next(items, None)
    except ApiError as e:
        if e.status_code != HTTPStatus.FORBIDDEN:
            raise
        return False
    return True


def _report_access(client: PretalxClient, args: argparse.Namespace) -> AccessReport:
    """Find out what the token can do.

    Args:
        client: The client to use.
        args: The parsed arguments.

    Returns:
        The report.

    Raises:
        PretalxError: pretalx rejected the token.
        ApiError: pretalx answered with any other error.
    """
    # find_token and find_event prefer the settings too.
    is_saved = not args.settings.get('PRETALX_TOKEN')
    token_source = 'credential manager' if is_saved else 'PRETALX_TOKEN'
    try:
        server = client.get_server()
    except ApiError as e:
        if e.status_code != HTTPStatus.UNAUTHORIZED:
            raise
        fix = 'run "pretalx login"' if is_saved else 'change PRETALX_TOKEN'
        msg = (
            f'{client.base_url} rejected the token from {TOKEN_SOURCES[token_source]} ({e.detail}) It may be mistyped, '
            f'expired or revoked. Check it at {client.base_url}/orga/me, then {fix}.'
        )
        raise PretalxError(msg) from e

    report = AccessReport(
        url=client.base_url,
        version=server.version,
        api_version=server.api_version,
        token_source=token_source,
    )
    if not client.event:
        return report

    report.event = client.event
    if args.event:
        report.event_source = '--event'
    else:
        report.event_source = 'PRETALX_EVENT' if args.settings.get('PRETALX_EVENT') else 'use-event'
    try:
        report.event_name = client.get_event().name
    except ApiError as e:
        if e.status_code != HTTPStatus.NOT_FOUND:
            raise
        return report
    report.can_list_submissions = _can_list(client.list_submissions())
    report.can_list_reviews = _can_list(client.list_reviews())
    return report


def show_access(client: PretalxClient, args: argparse.Namespace) -> None:
    """Show the server, where the token and event come from, and what the token can read.

    Args:
        client: The client to use.
        args: The parsed arguments.
    """
    report = _report_access(client, args)
    if args.json:
        _show_json(report)
        return

    fields = {
        'Server': f'{report.url} (pretalx {report.version}, API {report.api_version or "version unknown"})',
        'Token': f'accepted, from {TOKEN_SOURCES[report.token_source]}',
    }
    if not report.event:
        fields['Event'] = 'none chosen. Run "pretalx use-event SLUG", or use --event.'
    elif report.event_name is None:
        fields['Event'] = f"{report.event}, from {report.event_source}. No such event, or your token can't see it."
    else:
        fields['Event'] = f'{report.event}: {report.event_name}, from {report.event_source}'
        fields['List submissions'] = 'yes' if report.can_list_submissions else 'no'
        fields['List reviews'] = 'yes' if report.can_list_reviews else 'no'
    for label, value in fields.items():
        LOG.info('%-18s%s', f'{label}:', value)
    LOG.info('\n%s See %s/orga/me.', NOT_EXPOSED, report.url)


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
    LOG.info('Saved the token for %s in your system credential manager.', args.url)
    if args.settings.get('PRETALX_TOKEN'):
        LOG.warning('PRETALX_TOKEN is also set, in the environment or a .env file, and is used instead.')
    if not find_event(args.settings, args.url):
        LOG.info('Next, choose an event with "pretalx use-event SLUG". "pretalx events -q NAME" searches for it.')


def logout(args: argparse.Namespace) -> None:
    """Delete the saved API token and event.

    Args:
        args: The parsed arguments.
    """
    # The event goes first, so it's deleted even if the credential manager fails.
    if delete_event(args.url):
        LOG.info('Deleted the saved event for %s.', args.url)
    deleted = delete_token(args.url)
    LOG.info('%s saved token for %s.', 'Deleted the' if deleted else 'There is no', args.url)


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
    add_logging_options(server)

    output = argparse.ArgumentParser(add_help=False, parents=[server])
    output.add_argument('--json', action='store_true', help='Print JSON instead of text.')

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
    parser.add_argument('--version', action='version', version=f'%(prog)s {version("pretalx")}')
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
        'status',
        parents=[common],
        help='Check your API token, and show what it can read.',
        description='Check that pretalx accepts your API token, and show where the token and the current event come '
        f'from, and whether the token can list submissions and reviews. {NOT_EXPOSED}',
    )
    command.set_defaults(func=show_access, needs_event=False)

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


def _run(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """Run the chosen command, logging the error if it fails.

    Args:
        parser: The parser, to report missing settings with.
        args: The parsed arguments.

    Returns:
        The exit code: 0, or 1 if the command failed.
    """
    try:
        if account_func := getattr(args, 'account_func', None):
            account_func(args)
            return 0

        event = args.event or find_event(args.settings, args.url)
        if not event and getattr(args, 'needs_event', True):
            parser.error('no event chosen: run "pretalx use-event SLUG", or use --event')
        # The token has no option, so that it doesn't end up in shell history or process listings.
        if not (token := find_token(args.settings, args.url)):
            parser.error(f'no API token for {args.url}: run "pretalx login", or set PRETALX_TOKEN')
        args.func(PretalxClient(event, token, args.url), args)
    except BrokenPipeError:
        # Whatever the output was piped to has stopped reading, such as `head`. Python would fail again when it flushes
        # stdout on exit, so give it somewhere to write.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
    except (PretalxError, RequestException, ValidationError, KeyringError, OSError) as e:
        LOG.debug('Command failed', exc_info=True)
        LOG.error('Error: %s', e)  # noqa: TRY400  # The traceback is in the debug log.
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Parse the command line and run the chosen command.

    Args:
        argv: Command line arguments. None reads them from `sys.argv`.

    Returns:
        The exit code: 0, or 1 if the command failed.
    """
    parser = build_parser(load_settings())
    args = parser.parse_args(argv)
    try:
        with log_to_outputs(args):
            return _run(parser, args)
    except OSError as e:
        parser.error(f"can't write to the log file: {e}")


# endregion
