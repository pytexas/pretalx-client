"""Logging for the command line: its options, and the console and file handlers they set up."""

import argparse
import logging
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import TextIO

CLI_LOGGER = 'pretalx.cli'
API_LOGGER = 'pretalx.api'
CONSOLE_FORMAT = '%(message)s'
FILE_FORMAT = '%(asctime)s %(levelname)s %(name)s %(message)s'


# region Formatting and filtering
class SafeFormatter(logging.Formatter):
    """Formats records without control characters, since submitters could use them to send escape codes to a terminal."""

    def format(self, record: logging.LogRecord) -> str:
        """Format a record, keeping only printable characters, line breaks and tabs."""
        return ''.join(c for c in super().format(record) if c.isprintable() or c in '\n\t')


class ConsoleHandler(logging.StreamHandler):
    """Writes records to a stream, and lets errors reach the caller.

    By default, logging prints a traceback and carries on, such as when output is piped to `head` and it exits.
    """

    def handleError(self, record: logging.LogRecord) -> None:  # noqa: ARG002, N802
        """Raise the error being handled."""
        raise  # noqa: PLE0704


def _is_result(record: logging.LogRecord) -> bool:
    """Check whether a record is a command's result, not a diagnostic."""
    return record.name == CLI_LOGGER and record.levelno == logging.INFO


def _is_selected(record: logging.LogRecord, levels: dict[str, int]) -> bool:
    """Check whether the console should show a record.

    Args:
        record: The record.
        levels: The lowest level to show, by logger name. The closest parent of the record's logger counts, and an
            empty name is every logger's parent.

    Returns:
        Whether to show it.
    """
    name = record.name
    while name not in levels:
        if not name:
            return False
        name = name.rpartition('.')[0]
    return record.levelno >= levels[name]


# endregion


# region Options
def _parse_level(value: str) -> int:
    """Parse a level name in any case.

    Args:
        value: The name, such as `debug`.

    Returns:
        The level's number.

    Raises:
        argparse.ArgumentTypeError: There's no such level.
    """
    levels = logging.getLevelNamesMapping()
    if value.upper() not in levels:
        msg = f'{value!r} is not a level. Use one of: DEBUG, INFO, WARNING, ERROR, CRITICAL.'
        raise argparse.ArgumentTypeError(msg)
    return levels[value.upper()]


def _parse_format(value: str) -> str:
    """Check a log format by trying it, since logging only notices an unknown field when it writes a record.

    Args:
        value: The format, in logging's `%` style.

    Returns:
        The same format.

    Raises:
        argparse.ArgumentTypeError: The format doesn't work.
    """
    try:
        logging.Formatter(value).format(logging.makeLogRecord({}))
    except (KeyError, TypeError, ValueError) as e:
        msg = f'{value!r} is not a log format: {e}'
        raise argparse.ArgumentTypeError(msg) from e
    return value


def _parse_logger(value: str) -> tuple[str, int]:
    """Parse a logger to show on the console.

    Args:
        value: `NAME=LEVEL`. The name `root` means every logger.

    Returns:
        The logger's name, empty for the root, and its level.

    Raises:
        argparse.ArgumentTypeError: It isn't a pair.
    """
    name, _, level = value.partition('=')
    if not (name and level):
        msg = f'{value!r} is not a NAME=LEVEL pair, such as pretalx=DEBUG.'
        raise argparse.ArgumentTypeError(msg)
    return '' if name == 'root' else name, _parse_level(level)


def add_logging_options(parser: argparse.ArgumentParser) -> None:
    """Add the logging options to a parser."""
    group = parser.add_argument_group('logging')
    group.add_argument(
        '--log-cli-level',
        type=_parse_level,
        default='INFO',
        metavar='LEVEL',
        help=f'Lowest level to show from {CLI_LOGGER}. Defaults to INFO. Higher levels hide results, and ERROR also '
        'hides rate limit warnings.',
    )
    group.add_argument(
        '--log-cli-format',
        type=_parse_format,
        default=CONSOLE_FORMAT,
        metavar='FORMAT',
        help='Format of what is shown. Defaults to only the message.',
    )
    group.add_argument(
        '--logger',
        type=_parse_logger,
        nargs='+',
        action='extend',
        default=[],
        metavar='NAME=LEVEL',
        help=f'Also show these loggers, each from its own level, such as pretalx=DEBUG. {CLI_LOGGER} and warnings '
        f'from {API_LOGGER} are already shown, and root means every logger. Put this after the submission code or '
        'event slug.',
    )
    group.add_argument(
        '--log-file-path',
        type=Path,
        metavar='FILE',
        help='File to add logs to, including the results. Defaults to none.',
    )
    group.add_argument(
        '--log-file-level',
        type=_parse_level,
        default='INFO',
        metavar='LEVEL',
        help='Lowest level to write to the file, from every logger. Defaults to INFO.',
    )
    group.add_argument(
        '--log-file-format',
        type=_parse_format,
        default=FILE_FORMAT,
        metavar='FORMAT',
        help='Format of the file. Defaults to the time, level, logger and message.',
    )


# endregion


# region Setup
def _build_console_handler(stream: TextIO, args: argparse.Namespace, levels: dict[str, int]) -> logging.Handler:
    """Build the handler for stdout, which gets results, or for stderr, which gets everything else.

    Args:
        stream: Either stream.
        args: The parsed logging options.
        levels: The lowest level to show, by logger name.

    Returns:
        The handler.
    """
    wants_results = stream is sys.stdout
    handler = ConsoleHandler(stream)
    handler.setFormatter(SafeFormatter(args.log_cli_format))
    handler.addFilter(lambda record: _is_result(record) == wants_results and _is_selected(record, levels))
    return handler


def _choose_levels(args: argparse.Namespace) -> dict[str, int]:
    """Choose which loggers the console shows.

    A logger named in `--logger` gets exactly that level. Otherwise the command's own output and the client's warnings
    are shown, since a command waiting for a rate limit would look frozen without them.

    Args:
        args: The parsed logging options.

    Returns:
        The lowest level to show, by logger name.
    """
    levels = dict(args.logger)
    defaults = {CLI_LOGGER: args.log_cli_level, API_LOGGER: max(args.log_cli_level, logging.WARNING)}
    # A parent's level can show more than the defaults, such as pretalx=DEBUG, but never hide results or warnings.
    parent_level = levels.get('pretalx', levels.get('', logging.CRITICAL))
    return {name: min(level, parent_level) for name, level in defaults.items()} | levels


@contextmanager
def log_to_outputs(args: argparse.Namespace) -> Generator[None]:
    """Send logs to the console, and to a file if one was given, until the context ends.

    Args:
        args: The parsed logging options.

    Yields:
        Nothing.
    """
    levels = _choose_levels(args)
    handlers = [_build_console_handler(stream, args, levels) for stream in (sys.stdout, sys.stderr)]
    lowest = min(levels.values())
    if args.log_file_path:
        args.log_file_path.touch(mode=0o600)  # Logs hold private reviews, so a new file is only for its owner.
        file_handler = logging.FileHandler(args.log_file_path, encoding='utf-8')
        file_handler.setLevel(args.log_file_level)
        file_handler.setFormatter(SafeFormatter(args.log_file_format))
        handlers.append(file_handler)
        lowest = min(lowest, args.log_file_level)

    root = logging.getLogger()
    original_level = root.level
    root.setLevel(lowest)
    for handler in handlers:
        root.addHandler(handler)
    try:
        yield
    finally:
        root.setLevel(original_level)
        for handler in handlers:
            root.removeHandler(handler)
            handler.close()


# endregion
