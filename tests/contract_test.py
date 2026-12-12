"""Contract tests: check that live pretalx still behaves as recorded.

Skipped unless `--run-live` is passed: `uv run pytest --run-live tests/contract_test.py`. A failure means pretalx
changed, or that recordings were made with a token with different permissions. Update the models if needed, re-record
with `uv run python -m tests.record`, and read the diff.

Failure messages name fields but never show live values, since CI logs are public.
"""

import pytest

from pretalx import PretalxClient
from pretalx.api import BASE_URL
from pretalx.config import find_event, find_token, load_settings

from .recording import CALLS, PAGE_SIZE, PUBLIC_EVENT, RecordingSet, capture, compare_shapes
from .schema import fetch_schema, load_schema

pytestmark = pytest.mark.live


def _find_drift(name: str, client: PretalxClient) -> list[str]:
    """Make a recorded set's calls live, and list how the responses differ from the recordings.

    The calls go through the real client, so a response its models can't read raises.

    Args:
        name: The recording set's name.
        client: The client to make the calls with.

    Returns:
        One message per difference.
    """
    recorded = {r.name: r for r in RecordingSet.load(name).recordings}
    live = {r.name: r for r in capture(client, CALLS[name])}
    drift = [f'{n}: not in both recorded and live' for n in sorted(recorded.keys() ^ live.keys())]
    for n in sorted(recorded.keys() & live.keys()):
        drift += [f'{n}: {d}' for d in compare_shapes(recorded[n].body, live[n].body)]
    return drift


def test_schema_matches_recording():
    """Test that the parts of the published schema the client uses haven't changed."""
    # Act
    recorded, live = load_schema(), fetch_schema()

    # Assert
    drift = [
        f'{section}.{field}: was {recorded[section].get(field)!r}, now {fields.get(field)!r}'
        for section, fields in live.items()
        for field in sorted(recorded.get(section, {}).keys() | fields.keys())
        if recorded.get(section, {}).get(field) != fields.get(field)
    ]
    assert not drift, '\n'.join(drift)


def test_public_responses_match_recordings():
    """Test that DemoCon's events and submissions still look as recorded, without a token."""
    # Act
    drift = _find_drift('public', PretalxClient(PUBLIC_EVENT, page_size=PAGE_SIZE))

    # Assert
    assert not drift, '\n'.join(drift)


@pytest.mark.needs_token
def test_private_responses_match_recordings():
    """Test that the current event's reviews, and a submission as its reviewers see it, still look as recorded."""
    # Arrange
    settings = load_settings()
    url = settings.get('PRETALX_URL', BASE_URL)
    client = PretalxClient(
        find_event(settings, url),
        find_token(settings, url),
        url,
        page_size=PAGE_SIZE,
    )

    # Act
    drift = _find_drift('private', client)

    # Assert
    assert not drift, '\n'.join(drift)
