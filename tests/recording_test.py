"""Tests for scrubbing recordings and comparing their shapes."""

import json

import pytest

from .recording import Recording, RecordingSet, compare_shapes, scrub

REAL = {
    'count': 80,
    'next': 'https://pretalx.com/api/events/realconf/reviews/?page=2',
    'results': [
        {
            'id': 4711,
            'submission': {'code': 'XK7QPL', 'title': {'en': 'Real title'}, 'state': 'rejected'},
            'user': {'code': 'ZZTOP9', 'email': 'real.person@gmail.com'},
            'score': '3.50',
            'mean_score': 3.75,
            'created': '2026-10-31T12:34:56+01:00',
            'added_by_a_future_version': 'Real secret',
            'flag': True,
            'nothing': None,
        }
    ],
}


def _recording(path: str, query: dict[str, str], body: object) -> Recording:
    """Build a recording of a successful GET.

    Args:
        path: The recording's path.
        query: The query parameters.
        body: The response's JSON.

    Returns:
        The recording.
    """
    return Recording(name='x', method='GET', path=path, query=query, status=200, body=body)


def test_scrub_leaves_no_real_value():
    """Test that every real value is replaced, even under keys the scrubber has never seen."""
    # Act
    scrubbed = scrub([_recording('reviews/', {'page': '1'}, REAL)], 'TEST')[0]

    # Assert
    text = scrubbed.model_dump_json()
    real = ['pretalx.com', '4711', 'XK7QPL', 'Real', 'rejected', 'ZZTOP9', 'gmail', '3.5', '3.75', '2026', 'secret']
    assert [value for value in real if value in text] == []


def test_scrub_keeps_shape_and_references():
    """Test that keys and types stay the same, and a code gets the same replacement in a body and a path."""
    # Act
    reviews, detail = scrub(
        [
            _recording('reviews/', {'page': '1'}, REAL),
            _recording('events/{event}/submissions/XK7QPL/', {}, {'code': 'XK7QPL'}),
        ],
        'TEST',
    )

    # Assert
    assert compare_shapes(REAL, reviews.body) == []
    code = reviews.body['results'][0]['submission']['code']
    assert detail.path == f'events/{{event}}/submissions/{code}/'
    assert detail.body == {'code': code}


@pytest.mark.parametrize(
    ('recorded', 'live', 'differences'),
    [
        ({'a': 1}, {'a': 2.5}, []),
        ({'a': None}, {'a': 'x'}, []),
        ({'a': []}, {'a': [1]}, []),
        ({'name': {'en': 'x'}}, {'name': {'de': 'y', 'pt-br': 'z'}}, []),
        ({'abc': 1}, {'abc': '1'}, ['abc: was number, now string']),
        ({'abc': 1}, {'abc': 1, 'new': 1}, ["(top level): new key 'new'"]),
        ({'abc': [{'old': 1, 'kept': 1}]}, {'abc': [{'kept': 1}] * 2}, ["abc[]: missing key 'old'"]),
    ],
)
def test_compare_shapes(recorded, live, differences):
    """Test that changed keys and types are reported once, and changed values aren't."""
    # Act and Assert
    assert compare_shapes(recorded, live) == differences


@pytest.mark.parametrize('name', ['public', 'private', 'posted'])
def test_recordings_are_scrubbed(name):
    """Test that the committed recordings hold no address other than made-up ones."""
    # Act
    text = json.dumps([r.model_dump() for r in RecordingSet.load(name).recordings])

    # Assert
    assert 'pretalx.com' not in text
    assert text.count('@') == text.count('@example.org')
