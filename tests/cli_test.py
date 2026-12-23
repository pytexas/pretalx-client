"""Tests for the command line, run in process against recorded responses."""

import io
import json
import re
from importlib.metadata import version

import pytest

from pretalx.cli import main
from pretalx.config import save_event

from .recording import RecordingSet

pytestmark = pytest.mark.usefixtures('cli_env')

PUBLIC = {r.name: r for r in RecordingSet.load('public').recordings}
PRIVATE = {r.name: r for r in RecordingSet.load('private').recordings}
SUBMISSION = PRIVATE['submissions detail'].body
CODE = SUBMISSION['code']


def test_submissions_prints_table(capsys):
    """Test that the table shows names instead of IDs."""
    # Act
    code = main(['submissions'])

    # Assert
    out = capsys.readouterr().out
    assert code == 0
    recorded = PUBLIC['submissions page 1'].body['results'][0]
    assert recorded['title'] in out
    assert recorded['speakers'][0]['name'] in out
    assert next(iter(recorded['submission_type']['name'].values())) in out


def test_show_prints_details(capsys):
    """Test that a submission is shown with its texts, its speakers' biographies and its answers."""
    # Arrange
    # pretalx leaves out the fields an event's CFP doesn't use, so which texts there are depends on the recording.
    texts = [SUBMISSION.get(key) for key in ('abstract', 'description', 'notes', 'internal_notes')]
    texts += [speaker['biography'] for speaker in SUBMISSION['speakers']]
    texts += [answer['answer'] for answer in SUBMISSION['answers']]
    expected = [text for text in texts if text]

    # Act
    main(['show', CODE])

    # Assert
    out = capsys.readouterr().out
    assert expected
    assert [text for text in expected if text not in out] == []


def test_show_json_has_speaker_pictures(fake, capsys):
    """Test that JSON output has the URL of a speaker's picture."""
    # Arrange
    # Not every recorded speaker has a picture, so give one to the first.
    url = 'https://example.org/picture.png'
    fake.answer_next(200, {**SUBMISSION, 'speakers': [{**SUBMISSION['speakers'][0], 'avatar_url': url}]})

    # Act
    main(['show', CODE, '--json'])

    # Assert
    assert json.loads(capsys.readouterr().out)['speakers'][0]['avatar_url'] == url


def test_control_characters_are_not_printed(fake, capsys):
    """Test that a submitter can't send escape codes to a reviewer's terminal."""
    # Arrange
    fake.answer_next(200, {**SUBMISSION, 'abstract': 'Red \x1b[31malert'})

    # Act
    main(['show', CODE])

    # Assert
    assert 'Red [31malert' in capsys.readouterr().out


@pytest.mark.parametrize('args', [['show', CODE], ['reviews']])
def test_json_is_valid_and_has_no_emails(args, capsys):
    """Test that JSON output parses, and leaves out speakers' and reviewers' email addresses."""
    # Act
    main([*args, '--json'])

    # Assert
    out = capsys.readouterr().out
    assert json.loads(out)
    assert '@' in json.dumps([r.body for r in PRIVATE.values()])
    assert '@' not in out


def test_reviews_full_prints_text(capsys):
    """Test that --full shows review text and scores."""
    # Act
    main(['reviews', '--full'])

    # Assert
    out = capsys.readouterr().out
    review = PRIVATE['reviews page 1'].body['results'][0]
    score = review['scores'][0]
    assert review['text'] in out
    assert f'{next(iter(score["category"]["name"].values()))}: {score["value"]}' in out


def test_post_review_sends_text_and_scores(fake, client, capsys, monkeypatch):
    """Test that a review with text from stdin and a named score is posted."""
    # Arrange
    monkeypatch.setattr('sys.stdin', io.StringIO('Great fit.\n\nAccept it.\n'))
    score = client.find_scores()[0]

    # Act
    code = main(['post-review', CODE, '-s', f'{score.category.name}={score.value}', '-f', '-'])

    # Assert
    assert code == 0
    assert fake.requests[-1].body == {'submission': CODE, 'text': 'Great fit.\n\nAccept it.', 'scores': [score.id]}
    assert 'Posted review 99' in capsys.readouterr().out


def test_post_review_dry_run_posts_nothing(fake, capsys):
    """Test that a dry run shows the review and only reads from pretalx."""
    # Act
    main(['post-review', CODE, '-s', '11', '-t', 'Nice.', '--dry-run'])

    # Assert
    assert {r.method for r in fake.requests} == {'GET'}
    assert SUBMISSION['title'] in capsys.readouterr().out


def test_empty_review_is_refused(fake, capsys):
    """Test that a review with neither text nor scores isn't sent."""
    # Act
    code = main(['post-review', CODE, '-t', '  '])

    # Assert
    assert code == 1
    assert not fake.requests
    assert 'Nothing to post' in capsys.readouterr().err


def test_login_saves_token_for_one_server(fake, capsys, monkeypatch):
    """Test that a saved token is used for its own server, is never printed, and isn't sent to another server."""
    # Arrange
    monkeypatch.delenv('PRETALX_TOKEN')
    monkeypatch.setattr('sys.stdin', io.StringIO('saved-token\n'))

    # Act
    login_code = main(['login'])
    show_code = main(['show', CODE])

    # Assert
    assert (login_code, show_code) == (0, 0)
    assert fake.requests[0].authorization == 'Token saved-token'
    output = capsys.readouterr()
    assert 'saved-token' not in output.out + output.err
    with pytest.raises(SystemExit):
        main(['show', CODE, '--url', 'https://other.example.org'])


def test_environment_token_wins_over_saved_one(fake, monkeypatch):
    """Test that PRETALX_TOKEN overrides the saved token."""
    # Arrange
    monkeypatch.setattr('sys.stdin', io.StringIO('saved-token'))
    main(['login'])

    # Act
    main(['show', CODE])

    # Assert
    assert fake.requests[0].authorization == 'Token test-token'


def test_logout_deletes_token(memory_keyring, capsys, monkeypatch):
    """Test that logging out deletes the saved token, and doing it again is harmless."""
    # Arrange
    monkeypatch.setattr('sys.stdin', io.StringIO('saved-token'))
    main(['login'])

    # Act
    codes = [main(['logout']), main(['logout'])]

    # Assert
    assert codes == [0, 0]
    assert not memory_keyring.passwords
    assert 'There is no saved token' in capsys.readouterr().out


def test_missing_token_is_a_usage_error(capsys, monkeypatch):
    """Test that the CLI says how to log in when there's no token."""
    # Arrange
    monkeypatch.delenv('PRETALX_TOKEN')

    # Act and Assert
    with pytest.raises(SystemExit):
        main(['submissions'])
    assert 'pretalx login' in capsys.readouterr().err


def test_version_prints_installed_version(capsys):
    """Test that --version shows the installed package's version, without needing a token or event."""
    # Act
    with pytest.raises(SystemExit) as exit_info:
        main(['--version'])

    # Assert
    assert exit_info.value.code == 0
    assert capsys.readouterr().out == f'pretalx {version("pretalx")}\n'


# region Token and access
def test_status_shows_server_event_and_access(fake, capsys):
    """Test that the versions, sources and permissions are shown, and the token isn't, with only reads sent."""
    # Act
    code = main(['status', '--log-cli-level', 'DEBUG', '--logger', 'root=DEBUG'])

    # Assert
    output = capsys.readouterr()
    server = PUBLIC['server'].body
    event = PUBLIC['event detail'].body
    assert code == 0
    assert f'{fake.url} (pretalx {server["version"]}, API {server["api_version"]})' in output.out
    assert 'accepted, from PRETALX_TOKEN' in output.out
    assert f'testconf: {event["name"]["en"]}, from PRETALX_EVENT' in output.out
    assert re.search(r'^List submissions: +yes$', output.out, re.MULTILINE)
    assert re.search(r'^List reviews: +yes$', output.out, re.MULTILINE)
    assert "doesn't say whose token this is" in output.out
    assert 'test-token' not in output.out + output.err
    assert {r.method for r in fake.requests} == {'GET'}


def test_status_json_names_saved_token_and_event(fake, capsys, monkeypatch):
    """Test that JSON output says when the token and event are the saved ones."""
    # Arrange
    monkeypatch.setattr('sys.stdin', io.StringIO('saved-token'))
    main(['login'])
    save_event(fake.url, 'saved')
    monkeypatch.delenv('PRETALX_TOKEN')
    monkeypatch.delenv('PRETALX_EVENT')
    capsys.readouterr()

    # Act
    main(['status', '--json'])

    # Assert
    out = capsys.readouterr().out
    server = PUBLIC['server'].body
    assert json.loads(out) == {
        'url': fake.url,
        'version': server['version'],
        'api_version': server['api_version'],
        'token_source': 'credential manager',
        'event': 'saved',
        'event_source': 'use-event',
        'event_name': PUBLIC['event detail'].body['name']['en'],
        'can_list_submissions': True,
        'can_list_reviews': True,
    }
    assert 'saved-token' not in out


def test_status_works_without_event(fake, capsys, monkeypatch):
    """Test that the token can be checked before an event is chosen."""
    # Arrange
    monkeypatch.delenv('PRETALX_EVENT')

    # Act
    code = main(['status'])

    # Assert
    out = capsys.readouterr().out
    assert code == 0
    assert 'accepted' in out
    assert 'none chosen' in out
    assert len(fake.requests) == 1


def test_status_reports_refused_reviews(fake, capsys):
    """Test that a reviewer who may not list reviews is told so, and the command still succeeds."""
    # Arrange
    for name in ('server', 'event detail', 'submissions page 1'):
        fake.answer_next(200, PUBLIC[name].body)
    fake.answer_next(403, {'detail': 'Not allowed.'})

    # Act
    code = main(['status', '--json', '--event', 'other'])

    # Assert
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report['event_source'] == '--event'
    assert (report['can_list_submissions'], report['can_list_reviews']) == (True, False)


def test_status_reports_unknown_event(fake, capsys):
    """Test that an event the token can't see is reported, without hiding that the token works."""
    # Arrange
    fake.answer_next(200, PUBLIC['server'].body)
    fake.answer_next(404, {'detail': 'Not found.'})

    # Act
    code = main(['status'])

    # Assert
    out = capsys.readouterr().out
    assert code == 0
    assert 'accepted' in out
    assert 'No such event' in out
    assert 'List submissions' not in out


@pytest.mark.parametrize(('is_saved', 'fix'), [(True, 'run "pretalx login"'), (False, 'change PRETALX_TOKEN')])
def test_status_explains_rejected_token(is_saved, fix, fake, capsys, monkeypatch):
    """Test that a rejected token is an error that says how to replace it, wherever it came from."""
    # Arrange
    if is_saved:
        monkeypatch.setattr('sys.stdin', io.StringIO('test-token'))
        main(['login'])
        monkeypatch.delenv('PRETALX_TOKEN')
        capsys.readouterr()
    fake.answer_next(401, {'detail': 'Invalid token.'})

    # Act
    code = main(['status', '--json'])

    # Assert
    output = capsys.readouterr()
    assert code == 1
    assert not output.out
    assert 'rejected the token' in output.err
    assert fix in output.err
    assert 'test-token' not in output.err


# endregion


# region Events


def _event(slug: str, is_public: bool, date: str) -> dict[str, object]:
    """Build an event as pretalx lists it.

    Args:
        slug: The event's slug, also used as its name.
        is_public: Whether everyone can see the event.
        date: The event's only day, in ISO format.

    Returns:
        The event's JSON.
    """
    return {'slug': slug, 'name': {'en': slug}, 'is_public': is_public, 'date_from': date, 'date_to': date}


def test_events_search_prints_matches(fake, capsys):
    """Test that a search is passed on to pretalx, and works with no event chosen."""
    # Act
    code = main(['events', '-q', 'democon'])

    # Assert
    assert code == 0
    assert PUBLIC['events'].body[0]['slug'] in capsys.readouterr().out


def test_events_hides_past_public_events(fake, capsys):
    """Test that past public events are left out, but a past private one isn't, since it's the user's."""
    # Arrange
    events = [
        _event('upcoming', True, '2099-01-01'),
        _event('past', True, '2020-01-01'),
        _event('mine', False, '2020-01-01'),
    ]
    fake.answer_next(200, events)
    fake.answer_next(200, events)

    # Act
    main(['events', '--json'])
    default = [e['slug'] for e in json.loads(capsys.readouterr().out)]
    main(['events', '--json', '--all'])
    everything = [e['slug'] for e in json.loads(capsys.readouterr().out)]

    # Assert
    assert default == ['upcoming', 'mine']
    assert everything == ['upcoming', 'past', 'mine']


def test_chosen_event_is_used_until_logout(fake, state_path, capsys, monkeypatch):
    """Test that use-event sets the event for later commands, and logging out forgets it."""
    # Arrange
    monkeypatch.delenv('PRETALX_EVENT')
    slug = PUBLIC['event detail'].body['slug']

    # Act
    main(['use-event', slug])
    main(['show', CODE])
    saved = json.loads(state_path.read_text())
    main(['logout'])

    # Assert
    assert fake.requests[-1].event == slug
    assert saved == {'events': {fake.url: slug}}
    assert not state_path.exists()
    with pytest.raises(SystemExit):
        main(['show', CODE])
    assert 'no event chosen' in capsys.readouterr().err


def test_unknown_event_is_not_saved(fake, state_path, capsys):
    """Test that a mistyped slug is an error that leaves the current event alone."""
    # Arrange
    fake.answer_next(404, {'detail': 'Not found.'})

    # Act
    code = main(['use-event', 'nope'])

    # Assert
    assert code == 1
    assert not state_path.exists()
    assert "No event 'nope'" in capsys.readouterr().err


def test_logout_keeps_other_servers_event(state_path):
    """Test that logging out of one server doesn't forget the event chosen on another."""
    # Arrange
    save_event('https://one.example.org', 'one')
    save_event('https://two.example.org/', 'two')

    # Act
    main(['logout', '--url', 'https://one.example.org'])

    # Assert
    assert json.loads(state_path.read_text()) == {'events': {'https://two.example.org': 'two'}}


# endregion
