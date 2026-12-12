"""Tests for the command line's logging options, against recorded responses."""

import json
import logging
import os
import re
import subprocess
import sys

import pytest

from pretalx.cli import main

from .recording import RecordingSet

pytestmark = pytest.mark.usefixtures('cli_env')

SUBMISSION = next(r for r in RecordingSet.load('private').recordings if r.name == 'submissions detail').body
CODE = SUBMISSION['code']


def test_console_shows_only_results_by_default(capsys):
    """Test that results go to stdout with nothing added, and nothing goes to stderr."""
    # Act
    main(['show', CODE])

    # Assert
    output = capsys.readouterr()
    assert output.out.startswith(f'{CODE}: {SUBMISSION["title"]}\n')
    assert not output.err


@pytest.mark.parametrize('logger', ['pretalx=DEBUG', 'pretalx.api=debug', 'root=DEBUG'])
def test_extra_logger_keeps_json_on_stdout_valid(logger, capsys):
    """Test that another logger's records go to stderr, and the results are still shown."""
    # Act
    main(['show', CODE, '--json', '--logger', logger])

    # Assert
    output = capsys.readouterr()
    assert json.loads(output.out)['code'] == CODE
    assert f'submissions/{CODE}/' in output.err


@pytest.mark.parametrize(
    'options',
    [
        ['--logger', 'pretalx.api=DEBUG', 'urllib3=DEBUG'],
        ['--logger', 'pretalx.api=DEBUG', '--logger', 'urllib3=DEBUG'],
    ],
)
def test_several_loggers_are_shown(options, capsys):
    """Test that several loggers can follow one --logger, or each have their own."""
    # Act
    main(['show', CODE, *options, '--log-cli-format', '%(name)s'])

    # Assert
    output = capsys.readouterr()
    assert {'pretalx.api', 'urllib3.connectionpool'} <= set(output.err.split())
    assert set(output.out.split()) == {'pretalx.cli'}


def test_closest_logger_decides_level(capsys):
    """Test that a logger's own level wins over its parent's."""
    # Act
    main(['show', CODE, '--logger', 'pretalx=DEBUG', 'pretalx.api=WARNING'])

    # Assert
    assert not capsys.readouterr().err


@pytest.mark.parametrize('logger', ['pretalx=WARNING', 'root=ERROR'])
def test_parent_logger_does_not_hide_results(logger, capsys):
    """Test that asking for a parent logger's warnings still shows the command's results."""
    # Act
    main(['show', CODE, '--logger', logger])

    # Assert
    assert capsys.readouterr().out.startswith(f'{CODE}: ')


@pytest.mark.parametrize(
    'options',
    [
        [],
        ['--log-cli-level', 'WARNING'],
        ['--logger', 'urllib3=ERROR'],
        ['--logger', 'pretalx=ERROR'],
        ['--logger', 'root=ERROR'],
        ['--log-cli-level', 'ERROR', '--logger', 'pretalx=WARNING'],
    ],
)
def test_rate_limit_wait_is_shown(options, fake, capsys):
    """Test that a wait is reported by default, and other loggers' levels don't hide it."""
    # Arrange
    fake.answer_next(429, {'detail': 'Throttled.'}, {'Retry-After': '0'})

    # Act
    main(['show', CODE, *options])

    # Assert
    assert capsys.readouterr().err == 'Rate limited by pretalx. Retrying in 0 seconds.\n'


def test_rate_limit_wait_keeps_json_on_stdout_valid(fake, capsys):
    """Test that a wait is reported on stderr, in the chosen format, so results can still be piped."""
    # Arrange
    fake.answer_next(429, {'detail': 'Throttled.'}, {'Retry-After': '0'})

    # Act
    main(['show', CODE, '--json', '--log-cli-format', '%(message)s'])
    plain = capsys.readouterr()
    fake.answer_next(429, {'detail': 'Throttled.'}, {'Retry-After': '0'})
    main(['show', CODE, '--log-cli-format', '%(levelname)s|%(name)s'])
    formatted = capsys.readouterr()

    # Assert
    assert json.loads(plain.out)['code'] == CODE
    assert 'Rate limited' in plain.err
    assert formatted.err == 'WARNING|pretalx.api\n'


@pytest.mark.parametrize(
    ('options', 'shows_results'),
    [(['--log-cli-level', 'ERROR'], False), (['--logger', 'pretalx.api=ERROR'], True)],
)
def test_rate_limit_wait_can_be_hidden(options, shows_results, fake, capsys):
    """Test that asking for only errors, from the command or from the API client, hides waits."""
    # Arrange
    fake.answer_next(429, {'detail': 'Throttled.'}, {'Retry-After': '0'})

    # Act
    code = main(['show', CODE, *options])

    # Assert
    output = capsys.readouterr()
    assert code == 0
    assert not output.err
    assert bool(output.out) == shows_results


def test_cli_log_level_hides_results(capsys):
    """Test that --log-cli-level sets the level of the command's own output."""
    # Act
    main(['show', CODE, '--log-cli-level', 'WARNING'])

    # Assert
    assert not capsys.readouterr().out


def test_log_format_changes_console(capsys):
    """Test that --log-cli-format applies to results."""
    # Act
    main(['show', CODE, '--log-cli-format', '%(levelname)s|%(name)s|%(message)s'])

    # Assert
    assert capsys.readouterr().out.startswith(f'INFO|pretalx.cli|{CODE}: ')


def test_log_file_gets_detailed_results(tmp_path, capsys):
    """Test that the file has the time, level, logger and message at INFO, and only its owner can read it."""
    # Arrange
    path = tmp_path / 'pretalx.log'

    # Act
    main(['show', CODE, '--log-file-path', str(path)])

    # Assert
    first_line = path.read_text(encoding='utf-8').splitlines()[0]
    assert re.fullmatch(rf'\d{{4}}-\d\d-\d\d \d\d:\d\d:\d\d,\d{{3}} INFO pretalx\.cli {CODE}: .+', first_line)
    assert 'DEBUG' not in path.read_text(encoding='utf-8')
    assert capsys.readouterr().out.startswith(f'{CODE}: ')
    if os.name == 'posix':
        assert path.stat().st_mode & 0o777 == 0o600


def test_log_file_level_and_format_are_separate_from_console(tmp_path, capsys):
    """Test that a detailed file doesn't make the console more detailed, and never holds the token."""
    # Arrange
    path = tmp_path / 'pretalx.log'

    # Act
    main(['show', CODE, '--log-file-path', str(path), '--log-file-level', 'DEBUG', '--log-file-format', '%(name)s'])
    names = set(path.read_text(encoding='utf-8').split())
    main(['show', CODE, '--log-file-path', str(path), '--log-file-level', 'DEBUG'])

    # Assert
    assert {'pretalx.cli', 'pretalx.api', 'urllib3.connectionpool'} <= names
    assert not capsys.readouterr().err
    assert 'test-token' not in path.read_text(encoding='utf-8')


def test_unusable_log_file_is_a_usage_error(tmp_path, capsys):
    """Test that a log file that can't be created stops the command with an explanation."""
    # Act and Assert
    with pytest.raises(SystemExit):
        main(['show', CODE, '--log-file-path', str(tmp_path / 'missing' / 'pretalx.log')])
    assert "can't write to the log file" in capsys.readouterr().err


@pytest.mark.parametrize(
    'option',
    [
        ['--log-cli-level', 'LOUD'],
        ['--log-cli-format', '%(nope)s'],
        ['--log-file-format', '%(message)'],
        ['--logger', '=DEBUG'],
        ['--logger', 'pretalx'],
        ['--logger', 'pretalx=LOUD'],
    ],
)
def test_bad_option_is_a_usage_error(option, capsys):
    """Test that a mistake in a logging option is reported before the command runs."""
    # Act and Assert
    with pytest.raises(SystemExit):
        main(['show', CODE, *option])
    assert f'argument {option[0]}' in capsys.readouterr().err


def test_logging_is_restored_afterwards():
    """Test that running a command leaves the process's logging as it was."""
    # Arrange
    root = logging.getLogger()
    before = root.level, list(root.handlers)

    # Act
    main(['show', CODE, '--logger', 'root=DEBUG'])

    # Assert
    assert (root.level, root.handlers) == before


@pytest.mark.skipif(os.name != 'posix', reason='uses a POSIX pipe')
def test_closed_pipe_ends_quietly():
    """Test that piping to a program that stops reading, such as `head`, prints no traceback."""
    # Arrange
    read_end, write_end = os.pipe()
    os.close(read_end)

    # Act
    result = subprocess.run(  # noqa: S603  # Runs this package with fixed arguments.
        [sys.executable, '-m', 'pretalx', 'show', CODE],
        stdout=write_end,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    os.close(write_end)

    # Assert
    assert result.returncode == 1
    assert not result.stderr
