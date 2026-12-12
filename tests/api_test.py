"""Tests for the API client, against recorded responses."""

import pytest

from pretalx import ApiError, ScoreError, SubmissionState

from .recording import RecordingSet

CODE = next(r for r in RecordingSet.load('private').recordings if r.name == 'submissions detail').body['code']


def test_list_reviews_gets_every_page_from_base_url(fake, client):
    """Test that paging doesn't follow `next` links, which the recordings point at another host."""
    # Act
    reviews = list(client.list_reviews())

    # Assert
    recorded = [r for r in RecordingSet.load('private').recordings if 'page' in r.query]
    assert [r.id for r in reviews] == [review['id'] for page in recorded for review in page.body['results']]
    assert [r.query['page'] for r in fake.requests] == [['1'], ['2']]


def test_token_wins_over_netrc(fake, client, tmp_path, monkeypatch):
    """Test that credentials for the host in a netrc file don't replace the token."""
    # Arrange
    netrc = tmp_path / 'netrc'
    netrc.write_text('machine 127.0.0.1 login someone password else\n')
    monkeypatch.setenv('NETRC', str(netrc))

    # Act
    client.get_submission(CODE)

    # Assert
    assert fake.requests[0].authorization == 'Token test-token'


def test_list_submissions_sends_filters(fake, client):
    """Test that filters become query parameters, and unused ones are left out."""
    # Arrange
    fake.answer_next(200, {'count': 0, 'next': None, 'previous': None, 'results': []})

    # Act
    list(client.list_submissions([SubmissionState.SUBMITTED, SubmissionState.ACCEPTED], search='snakes'))

    # Assert
    query = fake.requests[0].query
    assert query['state'] == ['submitted', 'accepted']
    assert query['q'] == ['snakes']
    assert 'track' not in query


def test_rate_limited_request_is_retried(fake, client):
    """Test that a 429 is retried after the time pretalx asks for."""
    # Arrange
    for _ in range(2):
        fake.answer_next(429, {'detail': 'Throttled.'}, {'Retry-After': '0'})

    # Act
    submission = client.get_submission(CODE)

    # Assert
    assert submission.code == CODE
    assert len(fake.requests) == 3


@pytest.mark.parametrize(
    ('status', 'body', 'detail'),
    [
        (404, {'detail': 'Not found.'}, 'Not found.'),
        (
            400,
            {'submission': ['You have already reviewed this submission.']},
            'submission: You have already reviewed this submission.',
        ),
    ],
)
def test_error_response_raises_with_reason(status, body, detail, fake, client):
    """Test that both kinds of pretalx error body are turned into an ApiError, and not retried."""
    # Arrange
    fake.answer_next(status, body)

    # Act
    with pytest.raises(ApiError) as error:
        client.create_review('ABC123', 'Nice.')

    # Assert
    assert error.value.status_code == status
    assert error.value.detail == detail
    assert len(fake.requests) == 1


def test_find_scores_lists_each_score_once(client):
    """Test that scores are deduplicated across reviews, and ordered by category and value."""
    # Act
    scores = client.find_scores()

    # Assert
    used = {s.id for review in client.list_reviews() for s in review.scores}
    assert len(scores) == len(used)
    assert {s.id for s in scores} == used
    assert scores == sorted(scores, key=lambda s: (s.category.id, s.value))


@pytest.mark.parametrize('template', ['{0.id}', '{0.category.name}={0.value}', '{0.category.name} = {0.value:.0f}'])
def test_resolve_scores_finds_id(template, client):
    """Test that a score can be given by ID or by value, however the number is written."""
    # Arrange
    score = client.find_scores()[0]

    # Act and Assert
    assert client.resolve_scores([template.format(score)]) == [score.id]


def test_resolve_scores_finds_label(client):
    """Test that a score can be given by its label, in any case."""
    # Arrange
    score = next((s for s in client.find_scores() if s.label), None)
    if not score:
        pytest.skip('no recorded score has a label')

    # Act and Assert
    assert client.resolve_scores([f'{score.category.name.upper()}={score.label.upper()}']) == [score.id]


@pytest.mark.parametrize('template', ['{0}', '{0}=987', 'No such category=1', '=3'])
def test_resolve_scores_rejects_unknown(template, client):
    """Test that a score that can't be matched is an error, not a guess."""
    # Arrange
    spec = template.format(client.find_scores()[0].category.name)

    # Act and Assert
    with pytest.raises(ScoreError):
        client.resolve_scores([spec])


def test_find_scores_explains_missing_permission(fake, client):
    """Test that a reviewer who can't list reviews is told where else to find score IDs."""
    # Arrange
    fake.answer_next(403, {'detail': 'Not allowed.'})

    # Act and Assert
    with pytest.raises(ScoreError, match='web review form'):
        client.find_scores()


def test_create_review_omits_empty_fields(fake, client):
    """Test that a text-only review has no scores key, since pretalx rejects an empty list."""
    # Act
    client.create_review('abc123', 'Nice.')

    # Assert
    assert fake.requests[0].body == {'submission': 'ABC123', 'text': 'Nice.'}
