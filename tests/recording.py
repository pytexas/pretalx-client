"""Recorded pretalx responses: making them, scrubbing them, loading them and comparing them with live ones.

`python -m tests.record` writes the recordings, `tests.fake.FakePretalx` serves them to tests, and `contract_test.py`
compares them with live pretalx.
"""

import contextlib
import re
from collections.abc import Callable
from itertools import islice
from pathlib import Path
from typing import Any, Self
from urllib.parse import parse_qsl, urlsplit

from pydantic import BaseModel
from requests import Response

from pretalx import ApiError, PretalxClient

RECORDINGS_DIR = Path(__file__).parent / 'recordings'
PUBLIC_EVENT = 'democon'  # pretalx.com's demo event: made-up data, and its submissions need no token.

PAGE_SIZE = 2
LIST_ITEMS = PAGE_SIZE + 1  # Enough to make every list two pages long.


# region Recordings
class Recording(BaseModel):
    """A request and the response pretalx gave it."""

    name: str
    method: str
    path: str  # Under /api/, with {event} for the event's slug.
    query: dict[str, str]
    status: int
    body: Any


class RecordingSet(BaseModel):
    """Recordings made together, so their IDs and codes refer to each other."""

    source: str  # Where the responses came from: live pretalx, or written by hand.
    recordings: list[Recording]

    @classmethod
    def load(cls, name: str) -> Self:
        """Load a set by its file name, without the extension."""
        return cls.model_validate_json((RECORDINGS_DIR / f'{name}.json').read_text(encoding='utf-8'))

    def save(self, name: str) -> None:
        """Write the set to its file."""
        (RECORDINGS_DIR / f'{name}.json').write_text(self.model_dump_json(indent=2) + '\n', encoding='utf-8')


# endregion


# region Capturing live responses
def make_public_calls(client: PretalxClient) -> None:
    """Make the calls that need no token."""
    client.list_events(PUBLIC_EVENT)
    client.get_event()
    first, *_ = islice(client.list_submissions(), LIST_ITEMS)
    client.get_submission(first.code)
    with contextlib.suppress(ApiError):
        client.get_submission('NOSUCH')
    client.get_server()


def make_private_calls(client: PretalxClient) -> None:
    """Make the calls that need a token which may list reviews. They only read."""
    first, *_ = islice(client.list_reviews(), LIST_ITEMS)
    client.get_submission(first.submission if isinstance(first.submission, str) else first.submission.code)


CALLS: dict[str, Callable[[PretalxClient], None]] = {'public': make_public_calls, 'private': make_private_calls}


def generalize_path(url_path: str) -> str:
    """Turn a URL's path into a recording's: without `/api/`, and with `{event}` for the event's slug."""
    return re.sub(r'^events/[^/]+/', 'events/{event}/', url_path.partition('/api/')[2])


def capture(client: PretalxClient, make_calls: Callable[[PretalxClient], None]) -> list[Recording]:
    """Record every response a client gets while making some calls.

    Args:
        client: The client to make the calls with.
        make_calls: Makes the calls.

    Returns:
        The recordings. They hold real data, so only save them after `scrub`.
    """
    captured: list[Recording] = []

    def keep(response: Response, **_: object) -> None:
        url = urlsplit(response.url)
        path = generalize_path(url.path)
        query = dict(parse_qsl(url.query))
        resource, *code = path.removeprefix('events/{event}/').strip('/').split('/')
        name = f'{resource} page {query["page"]}' if 'page' in query else f'{resource} detail' if code else resource
        name = name or ('event detail' if path else 'server')
        if not response.ok:
            name += f' {response.status_code}'
        captured.append(
            Recording(
                name=name,
                method=response.request.method or '',
                path=path,
                query=query,
                status=response.status_code,
                body=response.json(),
            )
        )

    client.session.hooks['response'].append(keep)
    try:
        make_calls(client)
    finally:
        client.session.hooks['response'].remove(keep)
    return captured


# endregion


# region Scrubbing
FIXED_BY_KEY = {
    'state': 'submitted',
    'pending_state': 'submitted',
    'content_locale': 'en',
    'locale': 'en',
    'color': '#000000',
}
CODE_TEMPLATE = '{prefix}{n}'
TEMPLATES_BY_FORMAT = [
    (r'-?\d+\.\d+', '{n}.00'),
    (r'\d{4}-\d{2}-\d{2}T.*', '2027-01-01T00:00:00Z'),
    (r'\d{4}-\d{2}-\d{2}', '2099-01-01'),  # Far off, so tests of upcoming events keep working.
    (r'https?://.*', 'https://example.org/{n}'),
    (r'[^ ]*@[^ ]*', 'person{n}@example.org'),
    (r'[A-Z0-9]{4,}', CODE_TEMPLATE),
]


class Scrubber:
    """Replaces every value in a response with a made-up one of the same kind.

    Nothing is kept for looking harmless, so a field pretalx adds later is scrubbed too. Even scores, states and IDs
    go, because a speaker could recognise their own submission by its place in a list. Equal values get equal
    replacements, so references between objects still work. Only object keys, booleans and nulls survive.
    """

    def __init__(self, code_prefix: str) -> None:
        """Create a scrubber with no replacements yet.

        Args:
            code_prefix: What made-up codes start with, to tell apart those from different recording sets.
        """
        self._code_prefix = code_prefix
        self._replacements: dict[tuple[str, Any], Any] = {}

    def _replace(self, kind: str, value: Any, make: Callable[[int], Any]) -> Any:  # noqa: ANN401
        """Get a value's replacement, making one the first time.

        Args:
            kind: What the value is, since each kind is counted separately.
            value: The real value.
            make: Makes a replacement from a number that's new for this kind.

        Returns:
            The replacement.
        """
        if (kind, value) not in self._replacements:
            count = sum(k == kind for k, _ in self._replacements)
            self._replacements[kind, value] = make(count + 1)
        return self._replacements[kind, value]

    def _scrub_string(self, value: str, key: str) -> str:
        """Replace a string with one of the same format.

        Args:
            value: The string.
            key: The key it was under, to name free text after.

        Returns:
            The replacement.
        """
        if not value:
            return value
        if key in FIXED_BY_KEY:
            return FIXED_BY_KEY[key]
        if key == 'slug':
            return self._replace('slug', value, lambda n: f'made-up-event-{n}')
        for pattern, template in TEMPLATES_BY_FORMAT:
            if re.fullmatch(pattern, value, re.DOTALL):
                return self._replace(template, value, lambda n, t=template: t.format(n=n, prefix=self._code_prefix))
        return self._replace('text', value, lambda n: f'Made-up {key} {n}')

    def scrub_value(self, value: Any, key: str = '') -> Any:  # noqa: ANN401
        """Replace every value in some JSON.

        Args:
            value: The parsed JSON.
            key: The key it was under.

        Returns:
            New JSON with the same keys and types.

        Raises:
            TypeError: The value isn't something JSON can hold.
        """
        match value:
            case dict():
                # A multi-language string's keys are languages, so its text is named after the key above.
                return {k: self.scrub_value(v, key if is_i18n(value) else k) for k, v in value.items()}
            case list():
                return [self.scrub_value(v, key) for v in value]
            case str():
                return self._scrub_string(value, key)
            case bool() | None:
                return value
            case int():
                return self._replace('int', value, lambda n: n)
            case float():
                return 2.5
            case _:
                msg = f'Not a JSON value: {type(value).__name__}'
                raise TypeError(msg)

    def scrub_path(self, path: str) -> str:
        """Replace the codes in a path with the ones used in scrubbed responses."""
        return '/'.join(self._replacements.get((CODE_TEMPLATE, part), part) for part in path.split('/'))


def scrub(recordings: list[Recording], code_prefix: str) -> list[Recording]:
    """Make captured recordings safe to commit, and cut their lists off after the last recorded page.

    Args:
        recordings: Recordings of live responses, in the order they were made.
        code_prefix: What made-up codes start with.

    Returns:
        Recordings with no real values.
    """
    scrubber = Scrubber(code_prefix)
    scrubbed = []
    for recording in recordings:
        body = recording.body
        # An error's message comes from pretalx, and tests check it's passed on.
        body = scrubber.scrub_value(body) if recording.status < 400 else body
        scrubbed.append(recording.model_copy(update={'body': body, 'path': scrubber.scrub_path(recording.path)}))

    for path in {r.path for r in scrubbed}:
        pages = [r.body for r in scrubbed if r.path == path and 'page' in r.query]
        if pages:
            count = sum(len(page['results']) for page in pages)
            for page in pages:
                page['count'] = count
            pages[-1]['next'] = None
    return scrubbed


# endregion


# region Comparing
def is_i18n(value: Any) -> bool:  # noqa: ANN401
    """Check whether a JSON value is a multi-language string: an object with only language codes as keys."""
    return isinstance(value, dict) and all(re.fullmatch(r'[a-z]{2}(-[a-z]+)?', k) and k != 'id' for k in value)


def _json_type(value: Any) -> str:  # noqa: ANN401
    """Name the JSON type of a parsed value."""
    names = {bool: 'boolean', int: 'number', float: 'number', str: 'string', list: 'array', dict: 'object'}
    return names[type(value)]


def compare_shapes(recorded: Any, live: Any, path: str = '') -> list[str]:  # noqa: ANN401
    """Compare the keys and types in two JSON values, but not the values themselves.

    Null matches any type, and so does an empty list any list. Every live list item is compared with the first
    recorded one. Multi-language strings match whatever languages they have.

    Args:
        recorded: The recorded JSON.
        live: The live JSON.
        path: Where the values are in the whole response, for the messages.

    Returns:
        One message per difference, without any live values, which may be private.
    """
    if recorded is None or live is None or (is_i18n(recorded) and is_i18n(live)):
        return []
    where = path or '(top level)'
    if (was := _json_type(recorded)) != (now := _json_type(live)):
        return [f'{where}: was {was}, now {now}']

    differences = []
    if isinstance(recorded, dict):
        differences += [f'{where}: new key {k!r}' for k in sorted(live.keys() - recorded.keys())]
        differences += [f'{where}: missing key {k!r}' for k in sorted(recorded.keys() - live.keys())]
        for key in sorted(recorded.keys() & live.keys()):
            differences += compare_shapes(recorded[key], live[key], f'{path}.{key}'.lstrip('.'))
    elif isinstance(recorded, list) and recorded:
        for item in live:
            differences += compare_shapes(recorded[0], item, f'{path}[]')
    return list(dict.fromkeys(differences))


# endregion
